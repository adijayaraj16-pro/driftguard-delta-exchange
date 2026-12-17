"""
BTCUSD candles with a labelled fallback chain:
  1. Delta Demo testnet  /v2/history/candles          -> origin "testnet"  (REAL)
  2. Delta India public  /v2/history/candles          -> origin "public"   (REAL)
  3. last successful response saved on disk           -> origin "cached"   (REAL, but old)
  4. generated random walk                            -> origin "synthetic" (SYNTHETIC EXAMPLE DATA)
Also: verified contract multiplier from /v2/products/BTCUSD, cached the same way (never synthesised).
"""
import json
import os
import time
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .delta_client import PUBLIC_BASE, TESTNET_BASE, DeltaClient, DeltaError

LABELS = {"testnet": "REAL · Delta Demo (testnet)", "public": "REAL · Delta India public market data",
          "cached": "CACHED · last successful download", "synthetic": "SYNTHETIC EXAMPLE DATA, not real prices"}


@dataclass
class MarketData:
    df: pd.DataFrame
    origin: str
    label: str
    source: str
    fetched_utc: str
    errors: list = field(default_factory=list)

    @property
    def start(self):
        return self.df["time"].min() if len(self.df) else None

    @property
    def end(self):
        return self.df["time"].max() if len(self.df) else None


def _normalise(rows):
    if not isinstance(rows, list) or not rows:
        raise DeltaError("invalid_response", "no candles returned")
    df = pd.DataFrame(rows)
    need = {"time", "open", "high", "low", "close"}
    if not need.issubset(df.columns):
        raise DeltaError("invalid_response", "candles missing fields")
    df["time"] = pd.to_datetime(df["time"].astype("int64"), unit="s", utc=True)
    if "volume" not in df:
        df["volume"] = 0.0
    for c in ("open", "high", "low", "close", "volume"):
        if c in df:
            df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.dropna(subset=["close"]).sort_values("time").drop_duplicates("time").reset_index(drop=True)


def synthetic_candles(hours=24, resolution_min=5, start_price=46000.0, seed=42, now=None):
    now = int(now or time.time())
    n = hours * 60 // resolution_min
    rng = np.random.default_rng(seed)
    close = start_price * np.exp(np.cumsum(rng.normal(0, 0.0015, n)))
    t = pd.to_datetime(np.arange(now - n * resolution_min * 60, now, resolution_min * 60), unit="s", utc=True)
    return pd.DataFrame({"time": t, "open": close, "high": close * 1.001, "low": close * 0.999,
                         "close": close, "volume": 0.0})


def fetch_candles(cache_path, symbol="BTCUSD", resolution="5m", hours=24, clients=None, now=None):
    now = int(now or time.time())
    start = now - hours * 3600
    clients = clients if clients is not None else [("testnet", DeltaClient(TESTNET_BASE)),
                                                   ("public", DeltaClient(PUBLIC_BASE))]
    errors = []
    for origin, client in clients:
        src = f"{client.base}/v2/history/candles?resolution={resolution}&symbol={symbol}"
        try:
            df = _normalise(client.candles(symbol, resolution, start, now))
        except DeltaError as e:
            errors.append(f"{origin}: {e}")
            continue
        fetched = pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d %H:%M:%S UTC")
        os.makedirs(os.path.dirname(cache_path) or ".", exist_ok=True)
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump({"origin": origin, "source": src, "fetched_utc": fetched, "symbol": symbol,
                       "resolution": resolution,
                       "rows": [{"time": int(t.timestamp()), "open": o, "high": h, "low": l, "close": c,
                                 "volume": float(v) if pd.notna(v) else 0.0}
                                for t, o, h, l, c, v in df[["time", "open", "high", "low", "close", "volume"]]
                                .itertuples(index=False)]}, f)
        return MarketData(df, origin, LABELS[origin], src, fetched, errors)
    cached = load_cache(cache_path)
    if cached is not None:
        df, meta = cached
        return MarketData(df, "cached", f"{LABELS['cached']} ({meta['origin']}, {meta['fetched_utc']})",
                          meta["source"], meta["fetched_utc"], errors)
    return MarketData(synthetic_candles(hours, resolution_min=60 if resolution == "1h" else 5, now=now), "synthetic", LABELS["synthetic"],
                      "generated random walk (seed 42)", "n/a", errors)


def load_cache(cache_path):
    try:
        with open(cache_path, encoding="utf-8") as f:
            meta = json.load(f)
        return _normalise(meta["rows"]), meta
    except (OSError, ValueError, KeyError, DeltaError):
        return None


def contract_value(cache_path, symbol="BTCUSD", client=None):
    """Returns (contract_value_in_BTC, origin) or (None, reason). Verified: symbol must match, value > 0."""
    client = client or DeltaClient(TESTNET_BASE)
    try:
        p = client.product(symbol)
        cv = float(p.get("contract_value"))
        if p.get("symbol") != symbol or not cv > 0:
            raise DeltaError("invalid_response", "product symbol/contract_value mismatch")
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump({"symbol": symbol, "contract_value": cv, "base": client.base,
                       "fetched_utc": pd.Timestamp.now(tz="UTC").isoformat()}, f)
        return cv, f"verified from {client.base}/v2/products/{symbol}"
    except (DeltaError, TypeError, ValueError) as e:
        try:
            with open(cache_path, encoding="utf-8") as f:
                c = json.load(f)
            if c.get("symbol") == symbol and float(c["contract_value"]) > 0:
                return float(c["contract_value"]), f"cached ({c['fetched_utc'][:19]} UTC)"
        except (OSError, ValueError, KeyError):
            pass
        return None, f"contract multiplier could not be verified: {e}"
