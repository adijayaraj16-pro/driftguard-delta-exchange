"""
Regime Matcher.

1) Rolling rule on hourly BTCUSD candles (causal: each hour uses only past data)
     vol24  = annualised std of the last 24 hourly log returns
     ref    = median of vol24 over the previous 30 days (needs >= 7 days)
     volatility state:  STRESS   if vol24 >= 1.5 x ref
                        ELEVATED if vol24 >= 1.15 x ref
                        CALM     otherwise
     trend label (separate): UP / DOWN if |24h return| >= 1.5 x 24h volatility (scaled to 24h), else FLAT
   CALM / ELEVATED / STRESS matches the DriftGuard HMMs, whose middle state is medium volatility.
2) DriftGuard HMMs (trained offline, causal forward filter): last row of out/regimes.csv (daily) and
   out_delta/regimes.csv (Delta tick features), when those files exist.
"""
import os

import numpy as np
import pandas as pd

STATES = ("CALM", "ELEVATED", "STRESS")


def label(c1h: pd.DataFrame, stress=1.5, elevated=1.15, trend_z=1.5):
    d = c1h[["time", "close"]].sort_values("time").reset_index(drop=True).copy()
    r = np.log(d["close"]).diff()
    sd = r.rolling(24).std()
    d["vol24"] = sd * np.sqrt(24 * 365)
    d["vol_ref"] = d["vol24"].shift(1).rolling(24 * 30, min_periods=24 * 7).median()
    d["ret24"] = d["close"].pct_change(24)
    z = d["ret24"] / (sd * np.sqrt(24))
    ratio = d["vol24"] / d["vol_ref"]
    d["vol_ratio"] = ratio
    d["regime"] = np.select([ratio >= stress, ratio >= elevated, ratio.notna()], ["STRESS", "ELEVATED", "CALM"], None)
    d["trend"] = np.select([z >= trend_z, z <= -trend_z, z.notna()], ["UP", "DOWN", "FLAT"], None)
    return d


def regime_at(labels: pd.DataFrame, times: pd.Series):
    """Regime in force at each time (last completed hour before it)."""
    if not len(times):
        return pd.Series(dtype=object)
    lab = labels.dropna(subset=["regime"])[["time", "regime"]].sort_values("time").copy()
    lab["time"] = pd.to_datetime(lab["time"], utc=True).astype("datetime64[ns, UTC]")
    q = pd.DataFrame({"t": pd.to_datetime(times, utc=True).values}).reset_index()
    q["t"] = pd.to_datetime(q["t"], utc=True).astype("datetime64[ns, UTC]")
    m = pd.merge_asof(q.sort_values("t"), lab, left_on="t", right_on="time", direction="backward")
    return m.sort_values("index")["regime"].reset_index(drop=True)


def results_by_regime(trades: pd.DataFrame, regimes: pd.Series, min_n=5):
    t = trades.assign(regime=regimes.values)
    rows = []
    for st in STATES:
        g = t[t["regime"] == st]["net_pnl"]
        rows.append({"regime": st, "trades": len(g),
                     "win_rate": float((g > 0).mean()) if len(g) else None,
                     "avg_net_pnl": float(g.mean()) if len(g) else None,
                     "total_net_pnl": float(g.sum()) if len(g) else 0.0,
                     "verdict": "Insufficient history" if len(g) < min_n else
                     ("averaged a loss" if g.mean() < 0 else "averaged a profit")})
    unknown = int(t["regime"].isna().sum())
    return pd.DataFrame(rows), unknown


def hmm_latest(root):
    out = {}
    for name, sub in (("daily HMM (Binance + DVOL)", "out"), ("Delta-tick HMM", "out_delta")):
        p = os.path.join(root, sub, "regimes.csv")
        try:
            r = pd.read_csv(p)
            last = r.iloc[-1]
            pcols = [c for c in r.columns if c.startswith("p_")]
            reg = str(last["regime"])
            if reg == "TRENDING":           # daily model named its middle (medium-volatility) state TRENDING
                reg = "ELEVATED"
            out[name] = {"as_of": str(last.iloc[0])[:10], "regime": reg,
                         "probs": {c[2:].upper().replace("TRENDING", "ELEVATED"): round(float(last[c]), 3) for c in pcols}}
        except (OSError, KeyError, IndexError, ValueError):
            continue
    return out
