"""Strategy Passport: the 'normal' that drift is measured against."""
import json
import time

import numpy as np
import pandas as pd

from . import config as C
from .paper import max_drawdown, simulate


def efficiency_ratio(close: pd.Series, window=72):
    """Kaufman efficiency: |net move| / sum of |moves| over the window. 1 = straight line, ~0 = choppy."""
    net = close.diff(window).abs()
    path = close.diff().abs().rolling(window).sum()
    return (net / path.replace(0, np.nan)).dropna()


def regime_stats(candles: pd.DataFrame, history: pd.DataFrame | None = None, window=72):
    c = candles["close"].astype(float)
    er = efficiency_ratio(c, window)
    er_med = float(er.median()) if len(er) else 0.0
    rets = np.log(c).diff().dropna()
    vol7 = float(rets.tail(24 * 7).std() * np.sqrt(24 * 365)) if len(rets) > 24 else 0.0
    ref = history if history is not None and len(history) > 24 * 30 else candles
    r2 = np.log(ref["close"].astype(float)).diff().dropna()
    roll = (r2.rolling(24 * 7).std() * np.sqrt(24 * 365)).dropna()
    pct = float((roll < vol7).mean()) if len(roll) else 0.5
    trend = "trending" if er_med >= 0.25 else "sideways"
    vol = "high-vol" if pct >= 0.7 else ("low-vol" if pct <= 0.3 else "normal-vol")
    return {"trend_strength": er_med, "trend": trend, "vol_ann": vol7, "vol_percentile": pct, "vol": vol,
            "label": f"{trend}, {vol}", "window_bars": window}


def baseline_stats(trades: pd.DataFrame, days: float):
    n = len(trades)
    if n == 0:
        return {"trades": 0, "trades_per_day": 0.0, "win_rate": None, "avg_win": None, "avg_loss": None,
                "fee_share": None, "expectancy": None, "pnl_std": None}
    net = trades["net"].astype(float)
    wins, losses = net[net > 0], net[net <= 0]
    gross_profit = float(trades.loc[trades["market"] > 0, "market"].sum())
    costs = float(trades["fees"].sum() + trades["funding"].clip(lower=0).sum() - trades["slippage"].sum())
    return {"trades": n, "trades_per_day": n / max(days, 1e-9), "win_rate": float((net > 0).mean()),
            "avg_win": float(wins.mean()) if len(wins) else None,
            "avg_loss": float(losses.mean()) if len(losses) else None,
            "fee_share": (costs / gross_profit) if gross_profit > 0 else None,
            "expectancy": float(net.mean()), "pnl_std": float(net.std(ddof=1)) if n > 1 else None}


def build(spec, product, candles: pd.DataFrame, funding_df=None, history=None, now=None, data_badge="REAL"):
    t0, t1 = candles["time"].min(), candles["time"].max()
    res = simulate(candles, spec, product, funding_df)
    days = (t1 - t0).total_seconds() / 86400.0
    stats = baseline_stats(res.trades, days)
    p = {"id": f"{spec.hash()}", "created_utc": pd.Timestamp(now or time.time(), unit="s", tz="UTC").isoformat(),
         "spec": spec.to_dict(), "spec_hash": spec.hash(),
         "window": {"start": str(t0), "end": str(t1), "days": round(days, 1), "candles": len(candles),
                    "timeframe": spec.timeframe, "prices_badge": data_badge},
         "designed_for_regime": regime_stats(candles, history),
         "baseline": stats, "baseline_badge": "PAPER",
         "max_drawdown": max_drawdown(res.equity["equity"]) if len(res.equity) else 0.0,
         "funding_badge": "ESTIMATE" if res.funding_estimate else "REAL",
         "guardrails": {"max_daily_loss": spec.max_daily_loss, "max_trades_day": spec.max_trades_day,
                        "size_cap_notional": spec.notional},
         "confidence": "low" if stats["trades"] < C.MIN_TRADES else "normal"}
    return p, res


def save(p):
    C.PASSPORTS.mkdir(parents=True, exist_ok=True)
    path = C.PASSPORTS / f"{p['id']}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(p, f, indent=2, default=str)
    return path


def load(pid):
    with open(C.PASSPORTS / f"{pid}.json", encoding="utf-8") as f:
        return json.load(f)
