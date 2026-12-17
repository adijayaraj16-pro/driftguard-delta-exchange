"""Advice: size ladder, shadow full-size copy, options and the choice log. Nothing is ever executed."""
import pandas as pd

from . import config as C
from dg.labels import fmt

STATE_SIZE = {"NOT ENOUGH DATA": C.LADDER[0], "HEALTHY": C.LADDER[0], "WATCH": C.LADDER[1], "ALERT": C.LADDER[2]}


def shadow_recovered(shadow_trades: pd.DataFrame, passport, k=C.RECOVERY_K):
    """Return-to-100% rule: the full-size shadow copy's last K trades have positive expectancy AND a win rate of
    at least (Passport win rate - 10 percentage points)."""
    if len(shadow_trades) < k:
        return False, f"Shadow copy has {len(shadow_trades)} of the {k} trades needed."
    last = shadow_trades["net"].astype(float).tail(k)
    wr0 = passport["baseline"].get("win_rate") or 0.0
    exp, wr = float(last.mean()), float((last > 0).mean())
    ok = exp > 0 and wr >= wr0 - 0.10
    return ok, (f"Shadow copy, last {k} trades: average {fmt(exp, '+,.2f')} USD per trade, win rate {fmt(wr, '.0%')} "
                f"(needs > 0 and >= {fmt(max(0.0, wr0 - 0.10), '.0%')}).")


def recommend(state, shadow_ok):
    size = STATE_SIZE.get(state, 1.0)
    if state in ("WATCH", "ALERT") and shadow_ok:
        return 1.0, "Shadow copy shows recovery: full size is allowed again."
    if state == "HEALTHY":
        return 1.0, "Nothing to advise: HEALTHY."
    if state == "NOT ENOUGH DATA":
        return 1.0, "Not enough trades yet to judge. Keep size small while learning."
    return size, f"{state}: trade at {fmt(size, '.0%')} of normal size until the shadow copy recovers."


def what_if(trades: pd.DataFrame, window=C.DRIFT_WINDOW, ladder_size=0.7):
    """ESTIMATE: scale the last window's P&L by each option's size (P&L scales ~linearly with size; fees too)."""
    last = trades["net"].astype(float).tail(window)
    base = float(last.sum())
    return [{"option": "Keep going (100%)", "size": 1.0, "pnl": base},
            {"option": f"Reduce to {fmt(ladder_size, '.0%')}", "size": ladder_size, "pnl": base * ladder_size},
            {"option": "Pause (0%)", "size": 0.0, "pnl": 0.0}]


def log_choice(log: list, choice, reason, state, at):
    log.append({"time": str(at), "state": state, "choice": choice, "reason": (reason or "").strip()[:300],
                "executed": "nothing (advice only)"})
    return log
