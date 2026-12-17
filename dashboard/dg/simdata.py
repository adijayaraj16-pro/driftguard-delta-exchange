"""Deterministic SIMULATED trade streams (seeded) for the demo's drift scenario. Clearly labelled SIMULATED."""
import numpy as np
import pandas as pd


def drift_scenario(passport, n_normal=24, n_drift=16, seed=11, start="2026-12-01", notional=30000.0):
    """Trades that match the Passport for n_normal trades, then drift: lower win rate, bigger losses, more fees.
    Components (market, slippage, fees, funding) sum exactly to net."""
    b = passport["baseline"]
    wr = b.get("win_rate") or 0.45
    aw = b.get("avg_win") or 60.0
    al = abs(b.get("avg_loss") or -40.0)
    rng = np.random.default_rng(seed)
    rows, t = [], pd.Timestamp(start, tz="UTC")
    fee_rt = 2 * 0.0005 * notional
    for i in range(n_normal + n_drift):
        drift = i >= n_normal
        p_win = max(0.05, wr - 0.30) if drift else wr
        win = rng.random() < p_win
        size = rng.uniform(0.6, 1.4)
        market = (aw + fee_rt) * size if win else -(al * (1.8 if drift else 1.0)) * size
        fees = fee_rt * (1.6 if drift else 1.0)
        slip = -abs(rng.normal(0.0002, 0.0001)) * notional * (2.0 if drift else 1.0)
        funding = 0.0001 * notional * rng.uniform(0, 1)
        hold = pd.Timedelta(hours=float(rng.uniform(3, 30) / (2.0 if drift else 1.0)))
        gap = pd.Timedelta(hours=float(rng.uniform(4, 40) / (2.5 if drift else 1.0)))
        t_in, t = t + gap, t + gap + hold
        rows.append({"entry_time": t_in, "exit_time": t, "side": "long" if rng.random() < 0.5 else "short",
                     "market": market, "slippage": slip, "fees": fees, "funding": funding,
                     "net": market + slip - fees - funding})
    return pd.DataFrame(rows)
