"""
Paper allocation (100/70/40/0%) for the NEXT trade, with confirmation and staged recovery.

  Baseline      : the first `baseline_n` closed trades of the stream, frozen.
  Checks after each closed trade (on the full-size paper copy, the "twin"):
      long  window = last `recent_n` trades     short window = last `short_n` trades
      threshold    = baseline win rate x (1 - drop)          (drop 20% -> 60% baseline gives 48%)
      severe       = baseline win rate x (1 - severe_drop)   (severe_drop 40%)
  Cut (one level at a time, 100% -> 70% -> 40%):
      both windows at/below the threshold (severe threshold for the 70 -> 40 step)
      for `confirm` consecutive closed trades.  A short losing streak that ends quickly does not cut.
  Restore (one level at a time, 40% -> 70% -> 100%):
      both windows ABOVE the threshold for `recover_confirm` consecutive closed trades on the twin.
  The twin always trades at 100%, so the evidence for recovery keeps coming in while allocation is reduced.
  An allocation decided after trade i applies to trade i+1.
"""
from dataclasses import dataclass

import numpy as np
import pandas as pd

LEVELS = [1.0, 0.7, 0.4, 0.0]
EPS = 1e-9


@dataclass
class AllocParams:
    baseline_n: int = 20
    recent_n: int = 10
    short_n: int = 5
    drop: float = 0.20
    severe_drop: float = 0.40
    confirm: int = 4
    recover_confirm: int = 5


def _wr(x):
    x = np.asarray(x, float)
    return float((x > 0).mean()) if len(x) else float("nan")


def run(net_pnl, p: AllocParams = AllocParams()):
    """Returns (steps DataFrame, changes list). steps has one row per closed trade."""
    x = [float(v) for v in net_pnl]
    rows, changes = [], []
    if len(x) < p.baseline_n + p.recent_n:
        return pd.DataFrame(), [{"status": "INSUFFICIENT",
                                 "reason": f"Insufficient history: {len(x)} closed trades, need "
                                           f"{p.baseline_n + p.recent_n} ({p.baseline_n} baseline + {p.recent_n} recent)"}]
    base_wr = _wr(x[:p.baseline_n])
    thr, sev = base_wr * (1 - p.drop), base_wr * (1 - p.severe_drop)
    alloc, bad, severe, good = 1.0, 0, 0, 0
    for i in range(len(x)):
        applied = alloc
        state, reason = "BASELINE", ""
        lw = sw = float("nan")
        if i >= p.baseline_n + p.recent_n - 1:
            lw, sw = _wr(x[i - p.recent_n + 1:i + 1]), _wr(x[i - p.short_n + 1:i + 1])
            is_bad = lw <= thr + EPS and sw <= thr + EPS
            is_sev = lw <= sev + EPS and sw <= thr + EPS
            is_good = lw > thr + EPS and sw > thr + EPS
            bad = bad + 1 if is_bad else 0
            severe = severe + 1 if is_sev else 0
            good = good + 1 if is_good else 0
            state = "WATCH" if is_bad else "OK"
            new = alloc
            if alloc == 1.0 and bad >= p.confirm:
                new = 0.7
                reason = (f"cut: last {p.recent_n} win rate {lw:.0%} and last {p.short_n} {sw:.0%} both <= "
                          f"{thr:.0%} for {p.confirm} trades in a row")
            elif alloc == 0.7 and severe >= p.confirm:
                new = 0.4
                reason = (f"cut: last {p.recent_n} win rate {lw:.0%} <= severe {sev:.0%} and last {p.short_n} "
                          f"{sw:.0%} <= {thr:.0%} for {p.confirm} trades in a row")
            elif alloc == 0.4 and severe >= 2 * p.confirm:
                new = 0.0
                reason = (f"cut to 0%: still at/below severe {sev:.0%} for {2 * p.confirm} trades in a row at 40%")
            elif alloc < 1.0 and good >= p.recover_confirm:
                new = LEVELS[LEVELS.index(alloc) - 1]
                reason = (f"restore: full-size paper copy above {thr:.0%} on both windows for "
                          f"{p.recover_confirm} trades in a row (last {p.recent_n} {lw:.0%}, last {p.short_n} {sw:.0%})")
            elif bad and alloc == 1.0:
                reason = f"waiting for confirmation ({bad}/{p.confirm})"
            if new != alloc:
                changes.append({"trade": i + 1, "from": alloc, "to": new, "reason": reason,
                                "evidence": {"baseline_win_rate": base_wr, "threshold": thr, "severe_threshold": sev,
                                             "recent_win_rate": lw, "short_win_rate": sw},
                                "to_restore": None if new == 1.0 else
                                f"both windows above {thr:.0%} for {p.recover_confirm} consecutive closed trades"})
                alloc, bad, severe, good = new, 0, 0, 0
        rows.append({"trade": i + 1, "net_pnl": x[i], "alloc_applied": applied, "alloc_next": alloc,
                     "paper_full": x[i], "paper_throttled": applied * x[i], "recent_win_rate": lw,
                     "short_win_rate": sw, "state": state, "note": reason})
    df = pd.DataFrame(rows)
    return df, changes


def summary(steps: pd.DataFrame):
    out = {}
    for col in ("paper_full", "paper_throttled"):
        eq = steps[col].cumsum()
        out[col] = {"final_pnl": float(eq.iloc[-1]), "max_drawdown": float((eq.cummax() - eq).max())}
    return out


def scenario(kind, seed=3):
    """SIMULATED trade streams for replay (deterministic win/loss pattern, random sizes).
    deterioration : 20 baseline (65% wins) + 12 healthy + 14 broken (~14% wins) + 34 recovered (~80% wins)
    short_streak  : same healthy start, then 3 losses in a row, then healthy again"""
    rng = np.random.default_rng(seed)
    healthy = "WWLWLWWLWLWWLWWLWLWL"          # 13/20 = 65%
    pattern = {"deterioration": healthy + "WWLWWLWLWWLW" + "LLLLWLLLLLLWLL" + "WWWWLWWWWLWWWWWLWWWWLWWWWWLWWWWLWW",
               "short_streak": healthy + "WWLWWLWLWWLW" + "LLL" + "WWLWWLWWWLWWLWWWLWWLWWWLW"}[kind]
    out = []
    for c in pattern:
        out.append(round(float(rng.normal(60, 15)) if c == "W" else -round(float(rng.normal(45, 10)), 2), 2))
    return [abs(v) if c == "W" else -abs(v) for v, c in zip(out, pattern)]
