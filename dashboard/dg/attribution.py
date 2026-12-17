"""Loss attribution: market move, slippage, fees, funding. Components sum EXACTLY to net P&L."""
import pandas as pd
from dg.labels import fmt

PARTS = ["market", "slippage", "fees", "funding"]
DIAL_FOR = {"market": ("entry signal / regime", "the market moved against the position"),
            "slippage": ("order type / timeframe", "fills were worse than the expected price"),
            "fees": ("timeframe / max trades per day", "trading fees"),
            "funding": ("holding time", "funding paid while holding the perpetual")}


def split(trade) -> dict:
    """Signed contributions to net P&L (negative = cost). Residual is pure float rounding."""
    contrib = {"market": float(trade["market"]), "slippage": float(trade["slippage"]),
               "fees": -float(trade["fees"]), "funding": -float(trade["funding"])}
    total = sum(contrib.values())
    contrib["rounding"] = float(trade["net"]) - total
    assert abs(contrib["rounding"]) < 1e-6, "attribution must sum to net"
    contrib["net"] = float(trade["net"])
    return contrib


def split_all(trades: pd.DataFrame, losers_only=False) -> pd.DataFrame:
    t = trades[trades["net"] < 0] if losers_only else trades
    rows = [dict(split(r), trade=i + 1, exit_time=r["exit_time"]) for i, (_, r) in enumerate(t.iterrows())]
    return pd.DataFrame(rows)


def total(trades: pd.DataFrame) -> dict:
    if trades.empty:
        return {k: 0.0 for k in PARTS + ["rounding", "net"]}
    s = split_all(trades)
    out = {k: float(s[k].sum()) for k in PARTS + ["rounding"]}
    out["net"] = float(trades["net"].sum())
    out["rounding"] = out["net"] - sum(out[k] for k in PARTS)
    return out


def main_cause(contrib: dict):
    costs = {k: -contrib[k] for k in PARTS if contrib[k] < 0}
    if not costs:
        return None
    return max(costs, key=costs.get)


def sentence(contrib: dict, passport=None, recent_tpd=None):
    """Deterministic template (the mandatory fallback for the AI explanation)."""
    net = contrib["net"]
    if net >= 0:
        return f"No loss here: net {fmt(net, '+,.2f')} USD."
    cause = main_cause(contrib)
    parts = ", ".join(f"{k} {fmt(contrib[k], '+,.2f')}" for k in PARTS)
    s = f"Lost {fmt(abs(net), ',.2f')} USD ({parts} USD). The biggest part was {cause}: {DIAL_FOR[cause][1]}."
    if cause == "fees" and passport and recent_tpd and passport["baseline"].get("trades_per_day"):
        ratio = recent_tpd / passport["baseline"]["trades_per_day"]
        if ratio > 1.5:
            s += f" You are trading {fmt(ratio, '.1f')}x more often than the Passport expects."
    s += f" Dial to look at: {DIAL_FOR[cause][0]}."
    return s
