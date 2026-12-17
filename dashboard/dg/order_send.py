"""The ONE path in DriftGuard that sends an order, and only to Delta's Demo testnet.

Rules enforced here (and checked by tests/test_v2.py):
  * only when the trader clicks Send in the UI (confirmed=True is passed by that click handler only);
  * only to the Demo testnet host below; the host is fixed in code, not read from env or input;
  * only POST /v2/orders, only BTCUSD perpetual or BTC options, size capped;
  * never in offline mode, never without a key.
Credentials are used only to sign the request; they are never logged or returned.
"""
import json
import time

import requests

from .delta_client import USER_AGENT, offline, sign

DEMO_TESTNET = "https://cdn-ind.testnet.deltaex.org"      # Delta India Demo account. Never the live exchange.
LIVE_HOSTS = ("api.india.delta.exchange", "api.delta.exchange")
ORDER_PATH = "/v2/orders"
MAX_CONTRACTS = 5000
ALLOWED_KEYS = {"product_id", "product_symbol", "size", "side", "order_type", "limit_price", "reduce_only",
                "client_order_id", "time_in_force"}


class SendRefused(Exception):
    pass


def check(ticket, base=DEMO_TESTNET):
    """Raise SendRefused unless the ticket may go to the Demo testnet. Returns the JSON body string."""
    if base.rstrip("/") != DEMO_TESTNET or any(h in base for h in LIVE_HOSTS):
        raise SendRefused("orders go to the Delta Demo testnet only")
    if ticket.get("endpoint") != ORDER_PATH or ticket.get("verb") != "post":
        raise SendRefused("only POST /v2/orders tickets can be sent")
    b = dict(ticket.get("body") or {})
    if set(b) - ALLOWED_KEYS:
        raise SendRefused(f"unexpected fields: {sorted(set(b) - ALLOWED_KEYS)}")
    sym = str(b.get("product_symbol", ""))
    if not (sym == "BTCUSD" or sym.startswith(("C-BTC-", "P-BTC-"))):
        raise SendRefused("only BTCUSD or BTC options")
    if b.get("side") not in ("buy", "sell") or not isinstance(b.get("size"), int) or not 1 <= b["size"] <= MAX_CONTRACTS:
        raise SendRefused(f"side must be buy/sell and size 1-{MAX_CONTRACTS} contracts")
    if "limit_price" in b:
        b["limit_price"] = str(b["limit_price"])          # Delta takes decimals as strings
    return json.dumps(b, separators=(",", ":"))


def send_to_demo(ticket, api_key, api_secret, confirmed=False, base=DEMO_TESTNET, session=None, clock=time.time, timeout=8):
    """Send one ticket to the Delta Demo testnet. Called only from the Send button's click handler."""
    if confirmed is not True:
        raise SendRefused("not sent: the trader did not click Send")
    if offline():
        raise SendRefused("not sent: offline mode")
    if not (api_key and api_secret):
        raise SendRefused("not sent: no Delta Demo API key loaded")
    body = check(ticket, base)
    s = session or requests.Session()
    b = json.loads(body)
    try:                                   # Demo product ids differ from live ones: look the id up on the testnet itself
        pr = s.get(f"{DEMO_TESTNET}/v2/products/{b['product_symbol']}", headers={"User-Agent": USER_AGENT}, timeout=timeout)
        pid = (pr.json() or {}).get("result", {}).get("id")
        if isinstance(pid, int):
            b["product_id"] = pid
            b.pop("product_symbol", None)
            body = json.dumps(b, separators=(",", ":"))
    except Exception:  # noqa: BLE001  keep product_symbol
        pass
    ts = str(int(clock()))
    headers = {"api-key": api_key, "timestamp": ts, "signature": sign(api_secret, "POST", ts, ORDER_PATH, "", body),
               "User-Agent": USER_AGENT, "Content-Type": "application/json", "Accept": "application/json"}
    r = s.post(DEMO_TESTNET + ORDER_PATH, data=body, headers=headers, timeout=timeout)
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code >= 400 or not data.get("success"):
        err = data.get("error") if isinstance(data, dict) else None
        code = err.get("code") if isinstance(err, dict) else err
        return {"ok": False, "status": r.status_code, "error": str(code or "rejected")}
    res = data.get("result") or {}
    return {"ok": True, "status": r.status_code, "id": res.get("id"), "state": res.get("state"),
            "size": res.get("size"), "side": res.get("side"), "client_order_id": res.get("client_order_id")}
