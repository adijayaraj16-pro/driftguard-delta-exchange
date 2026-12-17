"""
Data layer: paged Delta candles, product specs, funding history, Trade Data candles, file cache, coverage.
All endpoints verified against docs.delta.exchange (see DECISIONS.md). Read-only GET calls only.
"""
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from . import config as C
from .delta_client import offline
from .labels import ESTIMATE, REAL, SIMULATED


def _logger():
    import logging
    from logging.handlers import RotatingFileHandler
    log = logging.getLogger("driftguard")
    if not log.handlers:
        try:
            C.LOGS.mkdir(parents=True, exist_ok=True)
            h = RotatingFileHandler(C.LOGS / "driftguard.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
            h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            log.addHandler(h)
            log.setLevel(logging.INFO)
        except OSError:
            pass
    return log

RES_SECONDS = {"1m": 60, "3m": 180, "5m": 300, "15m": 900, "30m": 1800, "1h": 3600, "2h": 7200, "4h": 14400,
               "6h": 21600, "1d": 86400, "1w": 604800}


@dataclass
class Series:
    df: pd.DataFrame
    badge: str
    source: str
    fetched_utc: str = ""
    notes: list = field(default_factory=list)


class LFSPointerError(RuntimeError):
    pass


def is_lfs_pointer(path) -> bool:
    p = Path(path)
    try:
        return p.stat().st_size < 1024 and p.read_bytes()[:40].startswith(b"version https://git-lfs")
    except OSError:
        return False


def check_not_lfs(path):
    if is_lfs_pointer(path):
        raise LFSPointerError(f"{Path(path).name} is a Git LFS pointer, not the real file. "
                              "Install Git LFS and run: git lfs pull")


def normalise_candles(rows, resolution="1h", now=None) -> pd.DataFrame:
    """Handles descending order, duplicates, NaN, ms timestamps, partial last candle. Returns UTC, ascending."""
    df = pd.DataFrame(rows)
    if df.empty or "time" not in df:
        return pd.DataFrame(columns=["time", "open", "high", "low", "close", "volume"])
    t = pd.to_numeric(df["time"], errors="coerce")
    if t.dropna().gt(1e11).any():          # milliseconds
        t = t / 1000.0
    df["time"] = pd.to_datetime(t, unit="s", utc=True).astype("datetime64[ns, UTC]")
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = pd.to_numeric(df[c], errors="coerce") if c in df else np.nan
    df["volume"] = df["volume"].fillna(0.0)
    df = df.dropna(subset=["time", "close"]).sort_values("time").drop_duplicates("time", keep="last")
    for c in ("open", "high", "low"):
        df[c] = df[c].fillna(df["close"])
    if now is not None:                     # drop the candle that is still forming
        step = RES_SECONDS.get(resolution, 3600)
        df = df[df["time"] + pd.Timedelta(seconds=step) <= pd.Timestamp(now, unit="s", tz="UTC")]
    return df[["time", "open", "high", "low", "close", "volume"]].reset_index(drop=True)


def gaps(df: pd.DataFrame, resolution="1h"):
    if len(df) < 2:
        return 0
    step = pd.Timedelta(seconds=RES_SECONDS.get(resolution, 3600))
    return int(((df["time"].diff() / step).fillna(1) - 1).clip(lower=0).sum())


def _get(host, path, params, session=None, timeout=C.HTTP_TIMEOUT, retries=3):
    if offline():
        raise ConnectionError("offline mode")
    s = session or requests
    for attempt in range(retries):
        try:
            r = s.get(host + path, params=params, timeout=timeout, headers={"User-Agent": "driftguard/2.0"})
        except requests.RequestException:
            if attempt == retries - 1:
                raise
            time.sleep(0.5 * 2 ** attempt)
            continue
        if r.status_code == 429 or r.status_code >= 500:
            if attempt == retries - 1:
                r.raise_for_status()
            time.sleep(0.5 * 2 ** attempt)
            continue
        r.raise_for_status()
        j = r.json()
        if isinstance(j, dict) and j.get("success") is False:
            raise RuntimeError(f"Delta error: {j.get('error')}")
        return j.get("result", j) if isinstance(j, dict) else j
    raise RuntimeError("unreachable")


def fetch_candles_paged(symbol, resolution, start, end, host=None, session=None, now=None):
    """Loops over [start, end) in windows of at most 2000 candles."""
    host = host or C.PUBLIC_HOST
    step = RES_SECONDS[resolution]
    rows, t = [], int(start)
    while t < end:
        t2 = min(int(end), t + step * C.CANDLES_PER_REQUEST)
        rows += _get(host, "/v2/history/candles", {"symbol": symbol, "resolution": resolution, "start": t, "end": t2},
                     session=session) or []
        t = t2
    return normalise_candles(rows, resolution, now=now)


# ---------------------------------------------------------------- file cache (schema versioned)
def _cache_path(name):
    return C.CACHE / f"{name}.json"


def save_cache(name, df: pd.DataFrame, meta: dict):
    C.CACHE.mkdir(parents=True, exist_ok=True)
    out = df.copy()
    out["time"] = (pd.to_datetime(out["time"], utc=True) - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(seconds=1)
    tmp = _cache_path(name).with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"schema_version": C.SCHEMA_VERSION, **meta, "rows": out.to_dict("records")}, f)
    tmp.replace(_cache_path(name))


def load_cache(name):
    try:
        with open(_cache_path(name), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    if d.get("schema_version") != C.SCHEMA_VERSION:
        return None
    df = pd.DataFrame(d["rows"])
    if df.empty:
        return None
    df["time"] = pd.to_datetime(df["time"].astype("int64"), unit="s", utc=True)
    if df["time"].min() < pd.Timestamp("2015-01-01", tz="UTC"):      # corrupt/old-format cache -> rebuild
        return None
    return df, d


def cached_or_fetch(name, fetch, badge_live=REAL, max_age_s=900, now=None):
    """Fresh cache -> use it; else try fetch; on any failure fall back to stale cache (marked offline)."""
    now = now or time.time()
    c = load_cache(name)
    if c is not None and now - c[1].get("fetched_ts", 0) < max_age_s:
        return Series(c[0], c[1].get("badge", badge_live), c[1].get("source", ""), c[1].get("fetched_utc", ""))
    try:
        df, source = fetch()
        if df is None or df.empty:
            raise RuntimeError("empty response")
        fetched = pd.Timestamp(now, unit="s", tz="UTC").strftime("%Y-%m-%d %H:%M:%S UTC")
        save_cache(name, df, {"badge": badge_live, "source": source, "fetched_utc": fetched, "fetched_ts": now})
        return Series(df, badge_live, source, fetched)
    except Exception as e:  # noqa: BLE001 - any network/API failure falls back to cache
        _logger().warning("fetch %s failed (%s); using cache=%s", name, type(e).__name__, c is not None)
        if c is not None:
            return Series(c[0], c[1].get("badge", badge_live), c[1].get("source", ""), c[1].get("fetched_utc", ""),
                          notes=[f"offline data: {type(e).__name__}"])
        raise


# ---------------------------------------------------------------- products, funding, candles
def product_spec(symbol=C.SYMBOL, session=None):
    """Returns (dict, badge). Reads contract value, fees, margins from /v2/products/{symbol}."""
    def fetch():
        p = _get(C.PUBLIC_HOST, f"/v2/products/{symbol}", None, session=session)
        im = float(p["initial_margin"]) / 100.0       # docs example "0.5" -> 0.5%
        spec = {"symbol": p["symbol"], "contract_value": float(p["contract_value"]), "tick_size": float(p["tick_size"]),
                "maker_fee": float(p["maker_commission_rate"]), "taker_fee": float(p["taker_commission_rate"]),
                "initial_margin": im, "maintenance_margin": float(p["maintenance_margin"]) / 100.0,
                "max_leverage": round(1.0 / im) if im > 0 else 100,
                "funding_interval_h": int((p.get("product_specs") or {}).get("rate_exchange_interval", 28800)) // 3600}
        return pd.DataFrame([{"time": pd.Timestamp.now(tz="UTC"), **spec}]), f"{C.PUBLIC_HOST}/v2/products/{symbol}"
    try:
        s = cached_or_fetch(f"product_{symbol}", fetch, max_age_s=86400)
        row = s.df.iloc[0].to_dict()
        row.pop("time", None)
        return row, REAL
    except Exception:  # noqa: BLE001
        d = dict(C.DEFAULT_PRODUCT, symbol=symbol, max_leverage=100)
        return d, ESTIMATE


def candles(resolution="1h", days=90, symbol=C.SYMBOL, now=None, session=None, max_age_s=900):
    now = int(now or time.time())
    start = now - days * 86400

    def fetch():
        df = fetch_candles_paged(symbol, resolution, start, now, session=session, now=now)
        return df, f"{C.PUBLIC_HOST}/v2/history/candles?symbol={symbol}&resolution={resolution}"
    return cached_or_fetch(f"candles_{symbol}_{resolution}_{days}d", fetch, max_age_s=max_age_s, now=now)


def funding_history(days=90, symbol=C.SYMBOL, now=None, session=None):
    """FUNDING:<symbol> candles. Value interpreted as funding rate in percent per funding interval (DECISIONS.md)."""
    now = int(now or time.time())

    def fetch():
        df = fetch_candles_paged(f"FUNDING:{symbol}", "1h", now - days * 86400, now, session=session)
        return df, f"{C.PUBLIC_HOST}/v2/history/candles?symbol=FUNDING:{symbol}"
    try:
        return cached_or_fetch(f"funding_{symbol}_{days}d", fetch, max_age_s=3600, now=now)
    except Exception:  # noqa: BLE001
        return None


def trade_data_candles(res="1h"):
    """Candles aggregated from Delta Trade Data dumps (scripts/build_hourly_candles.py --res 1h|5m).
    15m is resampled from 5m. None if that file has not been built."""
    base = "5m" if res in ("5m", "15m") else "1h"
    p = C.CACHE / f"candles_{base}_trade_data.csv"
    if res not in ("1h", "5m", "15m") or not p.exists():
        return None
    check_not_lfs(p)
    df = pd.read_csv(p)
    df["time"] = pd.to_datetime(df["time"], utc=True).astype("datetime64[ns, UTC]")
    if res == "15m":
        g = df.set_index("time").resample("15min")
        df = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(), "low": g["low"].min(),
                           "close": g["close"].last(), "volume": g["volume"].sum()}).dropna(subset=["close"]).reset_index()
    return Series(df, REAL, f"Delta Trade Data dumps, aggregated to {res} (scripts/build_hourly_candles.py)")


STRESS_API_DAYS = {"1h": 900, "15m": 60, "5m": 30}


def history_for_stress(now=None, res="1h"):
    """Longest real history available at `res`: Trade Data candles, extended with API/cached candles."""
    parts, src = [], []
    td = None
    try:
        td = trade_data_candles(res)
    except LFSPointerError as e:
        src.append(str(e))
    if td is None and res != "1h":
        return None
    if td is not None:
        parts.append(td.df[["time", "open", "high", "low", "close", "volume"]])
        src.append(td.source)
    try:
        api = candles(res, days=STRESS_API_DAYS.get(res, 30), now=now, max_age_s=6 * 3600)
        parts.append(api.df)
        src.append(api.source + (" (" + "; ".join(api.notes) + ")" if api.notes else ""))
    except Exception as e:  # noqa: BLE001
        src.append(f"API candles unavailable: {type(e).__name__}")
    if not parts:
        return None
    df = pd.concat(parts).sort_values("time").drop_duplicates("time", keep="last").reset_index(drop=True)
    df, n_fixed = clean_spikes(df)
    notes = [f"{n_fixed} isolated bad prints cleaned (see data.clean_spikes)"] if n_fixed else []
    return Series(df, REAL, " + ".join(src), notes=notes)


def simulated_candles(n=24 * 60, start_price=60000.0, seed=7, start="2026-10-01"):
    rng = np.random.default_rng(seed)
    r = rng.normal(0, 0.006, n)
    close = start_price * np.exp(np.cumsum(r))
    open_ = np.r_[start_price, close[:-1]]
    hi = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.002, n)))
    lo = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.002, n)))
    t = pd.date_range(start, periods=n, freq="h", tz="UTC")
    return pd.DataFrame({"time": t, "open": open_, "high": hi, "low": lo, "close": close, "volume": 0.0})


def coverage():
    out = {}
    try:
        td = trade_data_candles()
        if td is not None:
            out["trade_data_1h"] = {"first": str(td.df.time.min()), "last": str(td.df.time.max()), "rows": len(td.df),
                                    "gaps_h": gaps(td.df)}
    except LFSPointerError as e:
        out["trade_data_1h"] = {"error": str(e)}
    for name in sorted(p.stem for p in C.CACHE.glob("*.json")):
        c = load_cache(name)
        if c is not None and "time" in c[0]:
            out[name] = {"first": str(c[0].time.min()), "last": str(c[0].time.max()), "rows": len(c[0]),
                         "fetched_utc": c[1].get("fetched_utc", "")}
    return out


def clean_spikes(df: pd.DataFrame, thresh=0.05):
    """Isolated bad prints in raw trade data (single trades far from the market). Delta liquidates on MARK price,
    not on single trades, so an isolated spike would wrongly trigger stops/liquidations in a replay.
    Rule: a close > thresh away from BOTH the previous close and the next open (which agree within thresh/2) is set
    to their midpoint; a wick extending > thresh beyond the candle body AND beyond both neighbours' ranges is
    clipped to the larger neighbour range. Returns (clean_df, n_changed)."""
    d = df.sort_values("time").reset_index(drop=True).copy()
    if len(d) < 3:
        return d, 0
    o, h, l, c = (d[k].to_numpy(float).copy() for k in ("open", "high", "low", "close"))
    pc, no = np.r_[c[0], c[:-1]], np.r_[o[1:], o[-1]]
    ref = (pc + no) / 2
    bad_c = (np.abs(c / pc - 1) > thresh) & (np.abs(c / no - 1) > thresh) & (np.abs(pc / no - 1) < thresh / 2)
    bad_c[0] = bad_c[-1] = False
    c[bad_c] = ref[bad_c]
    body_hi, body_lo = np.maximum(o, c), np.minimum(o, c)
    nh = np.maximum(np.r_[h[0], h[:-1]], np.r_[h[1:], h[-1]])
    nl = np.minimum(np.r_[l[0], l[:-1]], np.r_[l[1:], l[-1]])
    bad_h = (h > body_hi * (1 + thresh)) & (h > nh * (1 + thresh))
    bad_l = (l < body_lo * (1 - thresh)) & (l < nl * (1 - thresh))
    h = np.where(bad_h, np.maximum(body_hi, nh), np.maximum(h, c))
    l = np.where(bad_l, np.minimum(body_lo, nl), np.minimum(l, c))
    d["close"], d["high"], d["low"] = c, h, l
    return d, int(bad_c.sum() + bad_h.sum() + bad_l.sum())


FUNDING_DAYS = 1000   # Delta's FUNDING:BTCUSD history reaches back to Mar 2024, covering every stress window


def option_chain(underlying="BTC", session=None, now=None):
    """Live BTC option chain (GET /v2/tickers, public). Columns: symbol, kind, strike, expiry (UTC 12:00),
    mark_price, mark_iv, bid, ask, spot. REAL when fetched, cached for offline use."""
    now = int(now or time.time())

    def fetch():
        res = _get(C.PUBLIC_HOST, "/v2/tickers", {"contract_types": "call_options,put_options",
                                                    "underlying_asset_symbols": underlying}, session=session)
        rows = []
        for x in res:
            try:
                p = x["symbol"].split("-")          # C-BTC-93000-290127
                q = x.get("quotes") or {}
                rows.append({"time": now, "symbol": x["symbol"], "kind": "call" if p[0] == "C" else "put",
                             "strike": float(p[2]),
                             "expiry": pd.Timestamp(f"20{p[3][4:6]}-{p[3][2:4]}-{p[3][0:2]} 12:00", tz="UTC"),
                             "mark_price": float(x["mark_price"]), "mark_iv": float(q.get("mark_iv") or x.get("mark_vol") or 0),
                             "bid": float(q.get("best_bid") or 0), "ask": float(q.get("best_ask") or 0),
                             "spot": float(x.get("spot_price") or 0)})
            except (KeyError, ValueError, IndexError, TypeError):
                continue
        df = pd.DataFrame(rows)
        df["expiry"] = df["expiry"].astype(str)
        return df, f"{C.PUBLIC_HOST}/v2/tickers?contract_types=call_options,put_options&underlying_asset_symbols={underlying}"
    try:
        s = cached_or_fetch(f"options_{underlying}", fetch, max_age_s=600, now=now)
    except Exception:  # noqa: BLE001
        return None
    s.df["expiry"] = pd.to_datetime(s.df["expiry"], utc=True)
    return s


def pick_option(chain: pd.DataFrame, kind: str, strike: float, expiry_days: float, now=None):
    """Listed contract closest to the wanted expiry, then to the wanted strike. Returns a row dict or None."""
    if chain is None or len(chain) == 0:
        return None
    now = pd.Timestamp(now or time.time(), unit="s", tz="UTC") if not isinstance(now, pd.Timestamp) else now
    c = chain[(chain["kind"] == kind) & (chain["expiry"] > now) & (chain["mark_iv"] > 0)].copy()
    if c.empty:
        return None
    c["dte"] = (c["expiry"] - now).dt.total_seconds() / 86400
    best_exp = c.loc[(c["dte"] - expiry_days).abs().idxmin(), "expiry"]
    c = c[c["expiry"] == best_exp]
    return c.loc[(c["strike"] - strike).abs().idxmin()].to_dict()
