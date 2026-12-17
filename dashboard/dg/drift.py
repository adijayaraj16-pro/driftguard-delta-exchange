"""
Drift detector on closed-trade net PnL.

  recent window   = last `recent_n` closed trades
  baseline window = the `baseline_n` closed trades immediately BEFORE the recent window (no overlap)
  WATCH           if recent win rate <= baseline win rate x (1 - drop), drop = 20% relative
                  (60% baseline -> WATCH at 48% or below)
  INSUFFICIENT    if fewer than recent_n + baseline_n closed trades
"""
from dataclasses import dataclass

import numpy as np
import pandas as pd
from dg.labels import fmt

EPS = 1e-9


def win_rate(x):
    x = np.asarray(x, float)
    return float((x > 0).mean()) if len(x) else float("nan")


def payoff_ratio(x):
    """average win / |average loss|; None when there are no wins or no losses."""
    x = np.asarray(x, float)
    w, l = x[x > 0], x[x < 0]
    if not len(w) or not len(l):
        return None
    return float(w.mean() / abs(l.mean()))


@dataclass
class DriftResult:
    status: str                 # OK | WATCH | INSUFFICIENT
    message: str
    n_trades: int
    baseline_win_rate: float = None
    recent_win_rate: float = None
    threshold: float = None
    baseline_payoff: float = None
    recent_payoff: float = None


def evaluate(net_pnl, recent_n=10, baseline_n=20, drop=0.20):
    x = list(net_pnl)
    need = recent_n + baseline_n
    if len(x) < need:
        return DriftResult("INSUFFICIENT", f"Insufficient history: {len(x)} closed trades, need {need} "
                           f"({baseline_n} baseline + {recent_n} recent)", len(x))
    recent, base = x[-recent_n:], x[-need:-recent_n]
    wb, wr = win_rate(base), win_rate(recent)
    thr = wb * (1 - drop)
    watch = wb > 0 and wr <= thr + EPS
    msg = (f"Recent win rate {fmt(wr, '.0%')} vs baseline {fmt(wb, '.0%')} (WATCH at {fmt(thr, '.0%')} or below)"
           + (" -> WATCH: performance has deteriorated" if watch else " -> OK"))
    return DriftResult("WATCH" if watch else "OK", msg, len(x), wb, wr, thr, payoff_ratio(base), payoff_ratio(recent))


def rolling_metrics(net_pnl, window=10):
    s = pd.Series(list(net_pnl), dtype=float)
    return pd.DataFrame({"trade": np.arange(1, len(s) + 1),
                         "rolling_win_rate": (s > 0).astype(float).rolling(window).mean(),
                         "rolling_payoff": s.rolling(window).apply(lambda w: payoff_ratio(w) or np.nan, raw=True),
                         "cum_net_pnl": s.cumsum()})


# =====================================================================================================
# v2 drift watch: live paper trades vs the Strategy Passport.
# Evidence: (1) losing streak that is unlikely given the Passport win rate (p < 0.05),
#           (2) CUSUM on standardised per-trade P&L below the Passport expectancy,
#           (3) cost share / trade frequency / volatility regime moved away from the Passport.
# States: NOT ENOUGH DATA, HEALTHY, WATCH, ALERT. Persistence before WATCH, hysteresis back to HEALTHY.
# =====================================================================================================
import math as _m

from . import config as _C

DIAL_MAP = {
    "losing_streak": ("entry signal", "Losses are bunching up more than this win rate normally allows."),
    "pnl_below_normal": ("entry signal / regime", "Average result per trade fell well below the Passport."),
    "fees_rising": ("timeframe / max trades per day", "Fees and funding now eat a much bigger share of profit."),
    "frequency_up": ("timeframe / max trades per day", "Trading much more often than the Passport expects."),
    "loss_size_up": ("stop loss / leverage", "Average loss is much bigger than normal: stop is too wide for current volatility, or leverage too high."),
    "regime_changed": ("strategy choice (regime)", "The market no longer looks like the one this strategy was built for."),
}


def p_streak_at_least(n, L, p_loss):
    """Probability of at least one run of >= L losses in n independent trades (exact, dynamic programming)."""
    if L <= 0:
        return 1.0
    if n < L or p_loss <= 0:
        return 0.0
    if p_loss >= 1:
        return 1.0
    # state = current run length (0..L-1); absorbing when it reaches L
    probs = [1.0] + [0.0] * (L - 1)
    hit = 0.0
    for _ in range(n):
        new = [0.0] * L
        for r, pr in enumerate(probs):
            if pr == 0:
                continue
            new[0] += pr * (1 - p_loss)
            if r + 1 >= L:
                hit += pr * p_loss
            else:
                new[r + 1] += pr * p_loss
        probs = new
    return hit


def longest_losing_streak(net):
    best = cur = 0
    for x in net:
        cur = cur + 1 if x <= 0 else 0
        best = max(best, cur)
    return best


def cusum_low(net, mu0, sd0, k=_C.CUSUM_K):
    s, path = 0.0, []
    sd0 = sd0 if sd0 and sd0 > 0 else 1.0
    for x in net:
        s = max(0.0, s + (mu0 - x) / sd0 - k)
        path.append(s)
    return path


def evidence(trades: pd.DataFrame, passport: dict, regime_now: dict | None = None, window=_C.DRIFT_WINDOW):
    """Evidence list for the most recent `window` trades. Each: {id, detail, strength (1 or 2)}."""
    b = passport["baseline"]
    net = trades["net"].astype(float).tolist()
    ev = []
    wr = b.get("win_rate")
    if wr is not None and 0 < wr < 1:
        recent = net[-window:]
        L = longest_losing_streak(recent)
        p = p_streak_at_least(len(recent), L, 1 - wr)
        if L >= 3 and p < _C.STREAK_P:
            ev.append({"id": "losing_streak", "strength": 2 if p < 0.01 else 1,
                       "detail": f"{L} losses in a row; with a {fmt(wr, '.0%')} win rate that happens by chance with p = {fmt(p, '.3f')}."})
    mu0, sd0 = b.get("expectancy"), b.get("pnl_std")
    if mu0 is not None and sd0:
        cs = cusum_low(net[-window * 2:], mu0, sd0)
        if cs and cs[-1] >= _C.CUSUM_H:
            ev.append({"id": "pnl_below_normal", "strength": 2 if cs[-1] >= 2 * _C.CUSUM_H else 1,
                       "detail": f"CUSUM of per-trade P&L below the Passport average = {fmt(cs[-1], '.1f')} (alarm at {_C.CUSUM_H})."})
    rt = trades.tail(window)
    gp = float(rt.loc[rt["market"] > 0, "market"].sum())
    cost = float(rt["fees"].sum() + rt["funding"].clip(lower=0).sum() - rt["slippage"].sum())
    fs0 = b.get("fee_share")
    if fs0 is not None and gp > 0 and cost / gp > max(2 * fs0, fs0 + 0.2):
        ev.append({"id": "fees_rising", "strength": 1, "detail": f"Costs take {fmt(cost / gp, '.0%')} of gross profit (Passport: {fmt(fs0, '.0%')})."})
    al0 = b.get("avg_loss")
    losses = rt.loc[rt["net"] <= 0, "net"]
    if al0 and len(losses) >= 3 and losses.mean() < 1.5 * al0:
        ev.append({"id": "loss_size_up", "strength": 1,
                   "detail": f"Average loss {fmt(losses.mean(), ',.0f')} USD vs {fmt(al0, ',.0f')} USD in the Passport."})
    tpd0 = b.get("trades_per_day")
    if tpd0 and len(rt) >= 5:
        span = (pd.Timestamp(rt["exit_time"].iloc[-1]) - pd.Timestamp(rt["entry_time"].iloc[0])).total_seconds() / 86400
        if span > 0 and len(rt) / span > 2 * tpd0:
            ev.append({"id": "frequency_up", "strength": 1,
                       "detail": f"{fmt(len(rt) / span, '.1f')} trades/day vs {fmt(tpd0, '.1f')} in the Passport."})
    if regime_now and regime_now.get("trend") != passport["designed_for_regime"]["trend"]:
        ev.append({"id": "regime_changed", "strength": 1,
                   "detail": f"Built for {passport['designed_for_regime']['label']}; market now {regime_now['label']}."})
    return ev


class DriftWatch:
    """Stateful watcher with persistence and hysteresis. Feed it once per closed trade."""

    def __init__(self, passport, min_trades=_C.MIN_TRADES, persist=_C.PERSIST, recover=_C.RECOVER):
        self.p, self.min_trades, self.persist, self.recover = passport, min_trades, persist, recover
        self.state, self.bad_run, self.clean_run = "NOT ENOUGH DATA", 0, 0
        self.timeline, self.ignored = [], []

    def update(self, trades: pd.DataFrame, at=None, regime_now=None):
        n = len(trades)
        if n < self.min_trades:
            return self._set("NOT ENOUGH DATA", at, [], n)
        ev = evidence(trades, self.p, regime_now)
        recent = trades["net"].astype(float).tolist()[-_C.DRIFT_WINDOW:]
        L = longest_losing_streak(recent)
        if L >= 3 and not any(e["id"] == "losing_streak" for e in ev):
            self.ignored.append({"at": at, "trade": n, "streak": L})
        strong = sum(e["strength"] for e in ev)
        if ev:
            self.bad_run, self.clean_run = self.bad_run + 1, 0
        else:
            self.bad_run, self.clean_run = 0, self.clean_run + 1
        new = self.state
        if self.state in ("NOT ENOUGH DATA", "HEALTHY"):
            new = "WATCH" if self.bad_run >= self.persist else "HEALTHY"
        if self.state == "WATCH" or new == "WATCH":
            if strong >= 3 and self.bad_run >= self.persist:
                new = "ALERT"
            elif self.clean_run >= self.recover:
                new = "HEALTHY"
            else:
                new = "WATCH"
        if self.state == "ALERT":
            new = "HEALTHY" if self.clean_run >= self.recover else ("ALERT" if ev else "WATCH")
        return self._set(new, at, ev, n)

    def _set(self, state, at, ev, n):
        if state != self.state:
            self.timeline.append({"at": at, "trade": n, "from": self.state, "to": state})
            self.state = state
        hurt = [{"dial": DIAL_MAP[e["id"]][0], "why": DIAL_MAP[e["id"]][1], "evidence": e["detail"]} for e in ev]
        return {"state": self.state, "evidence": ev, "dials": hurt, "trades": n}


def watch_series(trades: pd.DataFrame, passport, regime_now=None, min_trades=_C.MIN_TRADES):
    """Run the watcher trade by trade; returns (per-trade states DataFrame, watcher)."""
    w = DriftWatch(passport, min_trades=min_trades)
    rows = []
    for i in range(1, len(trades) + 1):
        r = w.update(trades.iloc[:i], at=trades["exit_time"].iloc[i - 1], regime_now=regime_now)
        rows.append({"trade": i, "time": trades["exit_time"].iloc[i - 1], "state": r["state"],
                     "evidence": "; ".join(e["id"] for e in r["evidence"])})
    return pd.DataFrame(rows), w
