"""
Minimal Delta Exchange REST client.

Signing (Delta API v2):
    signature = HMAC_SHA256(api_secret, METHOD + timestamp + path + query_string + body)
    - query_string is the exact string sent in the URL, including the leading "?" (or "" if none)
    - body is "" for GET
Headers: api-key, timestamp, signature, User-Agent.

Credentials are never logged, printed or included in exception messages.
"""
import hashlib
import hmac
import os
import os
import time
from urllib.parse import urlencode

import requests

TESTNET_BASE = os.environ.get("DELTA_TESTNET_URL", "https://cdn-ind.testnet.deltaex.org")
PUBLIC_BASE = os.environ.get("DELTA_PUBLIC_URL", "https://api.india.delta.exchange")
DEFAULT_TIMEOUT = float(os.environ.get("DG_TIMEOUT", "4"))
OUTAGE_MEMO_S = 60          # after a timeout/network error, skip that host for this long (no repeated waits)
_DOWN = {}                  # base url -> monotonic time of last timeout/network failure


def offline():
    """DG_OFFLINE=1: never touch the network (demo on a laptop with no internet)."""
    return os.environ.get("DG_OFFLINE", "").strip() in ("1", "true", "yes")
USER_AGENT = "driftguard-dashboard/1.0"


class DeltaError(Exception):
    """kind: missing_credentials | timeout | network | not_found | unauthorized | http | invalid_response"""

    def __init__(self, kind, message, status=None):
        super().__init__(message)
        self.kind, self.status = kind, status

    def __str__(self):
        s = f"[{self.kind}] {self.args[0]}"
        return s + (f" (HTTP {self.status})" if self.status else "")


def build_query(params):
    """Exact query string used BOTH in the URL and in the signature."""
    if not params:
        return ""
    return "?" + urlencode([(k, v) for k, v in params.items() if v is not None])


def sign(secret, method, timestamp, path, query_string="", body=""):
    msg = method.upper() + str(timestamp) + path + query_string + body
    return hmac.new(secret.encode("utf-8"), msg.encode("utf-8"), hashlib.sha256).hexdigest()


def load_credentials(secrets=None):
    """Environment variables first, then a Streamlit secrets mapping. Returns (key, secret) or (None, None)."""
    key, sec = os.environ.get("DELTA_API_KEY"), os.environ.get("DELTA_API_SECRET")
    if key and sec:
        return key, sec, "environment"
    if secrets is not None:
        try:
            if "DELTA_API_KEY" in secrets and "DELTA_API_SECRET" in secrets:
                return secrets["DELTA_API_KEY"], secrets["DELTA_API_SECRET"], "secrets.toml"
            if "delta" in secrets:
                d = secrets["delta"]
                if d.get("api_key") and d.get("api_secret"):
                    return d["api_key"], d["api_secret"], "secrets.toml"
        except Exception:
            pass
    return None, None, None


class DeltaClient:
    def __init__(self, base_url=TESTNET_BASE, api_key=None, api_secret=None, timeout=None, session=None, clock=time.time):
        self.base = base_url.rstrip("/")
        self._key, self._secret = api_key, api_secret
        self.timeout, self.session, self.clock = timeout or DEFAULT_TIMEOUT, session or requests.Session(), clock

    def __repr__(self):
        return f"DeltaClient({self.base}, credentials={'set' if self.has_credentials else 'missing'})"

    @property
    def has_credentials(self):
        return bool(self._key and self._secret)

    def get(self, path, params=None, auth=False):
        qs = build_query(params)
        headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
        if auth:
            if not self.has_credentials:
                raise DeltaError("missing_credentials", "Set DELTA_API_KEY and DELTA_API_SECRET (env or .streamlit/secrets.toml)")
            ts = str(int(self.clock()))
            headers.update({"api-key": self._key, "timestamp": ts,
                            "signature": sign(self._secret, "GET", ts, path, qs, "")})
        try:
            if offline():
                raise requests.ConnectionError("offline mode (DG_OFFLINE=1)")
            t_down = _DOWN.get(self.base)
            if t_down is not None and time.monotonic() - t_down < OUTAGE_MEMO_S:
                raise requests.ConnectionError("host unreachable moments ago; skipped")
            r = self.session.get(self.base + path + qs, headers=headers, timeout=self.timeout)
        except requests.Timeout:
            _DOWN[self.base] = time.monotonic()
            raise DeltaError("timeout", f"GET {path} timed out after {self.timeout}s")
        except requests.RequestException as e:
            if not offline() and "skipped" not in str(e):
                _DOWN[self.base] = time.monotonic()
            raise DeltaError("network", f"GET {path} failed: {type(e).__name__}{' (offline mode)' if offline() else ''}")
        try:
            data = r.json()
        except ValueError:
            data = None
        code = (data or {}).get("error", {}) if isinstance(data, dict) else None
        code = code.get("code") if isinstance(code, dict) else code
        if r.status_code == 404:
            raise DeltaError("not_found", f"GET {path} returned 404{f' ({code})' if code else ''}", 404)
        if r.status_code in (401, 403):
            raise DeltaError("unauthorized", f"GET {path} rejected{f': {code}' if code else ''}", r.status_code)
        if r.status_code >= 400:
            raise DeltaError("http", f"GET {path} failed{f': {code}' if code else ''}", r.status_code)
        if not isinstance(data, dict) or data.get("success") is not True or "result" not in data:
            raise DeltaError("invalid_response", f"GET {path} returned an unexpected payload", r.status_code)
        return data

    def get_all(self, path, params=None, auth=False, max_pages=5):
        params, out = dict(params or {}), []
        for _ in range(max_pages):
            data = self.get(path, params, auth)
            res = data["result"]
            if not isinstance(res, list):
                raise DeltaError("invalid_response", f"GET {path}: result is not a list")
            out.extend(res)
            after = (data.get("meta") or {}).get("after")
            if not after:
                break
            params["after"] = after
        return out

    # --- endpoints -------------------------------------------------------------------------
    def candles(self, symbol, resolution, start, end):
        return self.get("/v2/history/candles", {"resolution": resolution, "symbol": symbol,
                                                "start": int(start), "end": int(end)})["result"]

    def product(self, symbol):
        return self.get(f"/v2/products/{symbol}")["result"]

    def positions(self):
        res = self.get("/v2/positions/margined", auth=True)["result"]
        if not isinstance(res, list):
            raise DeltaError("invalid_response", "positions: result is not a list")
        return res

    def fills(self, page_size=100, max_pages=5):
        return self.get_all("/v2/fills", {"page_size": page_size}, auth=True, max_pages=max_pages)

    def wallet_transactions(self, max_pages=3):
        """Funding and other cash flows (read permission). Used for funding in the Loss Explainer."""
        return self.get_all("/v2/wallet/transactions", {"page_size": 100}, auth=True, max_pages=max_pages)
