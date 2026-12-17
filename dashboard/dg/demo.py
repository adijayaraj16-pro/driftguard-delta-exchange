"""
Demo mode: the DriftGuard story in 8 steps, one sentence each, built only from cached / simulated data
so it runs with no internet.  Pure functions here; Streamlit rendering lives in dg/demo_view.py.
"""
import json
import os

import pandas as pd

from . import allocation, drift, explain, fillcheck, regime, sample_data, trades

TITLES = ["Live market & regime", "Record the signal", "Fill Check", "Loss Explainer",
          "Strategy health → WATCH", "Allocation cut 100 → 70 → 40", "False alarm: DriftGuard holds",
          "Recovery & the trade-off"]
DEFAULT_CV = 0.001          # BTCUSD contract size; used only if neither live nor cached spec is available


def sim_book(cv):
    """SIMULATED account: fills, signals (last 8 round trips) and closed trades."""
    raw = sample_data.simulated_fills()
    fills = fillcheck.fills_frame(raw)
    sigs = sample_data.simulated_signals(raw)
    omap = dict(zip(sigs["order_id"], sigs["strategy"]))
    ct = trades.closed_trades(fills, cv, omap, "BTCUSD")
    return fills, sigs, ct


def load_or_make_example(path, cv):
    """Saved sanitized example if present (CACHED EXAMPLE), else one built from the simulated book (SIMULATED)."""
    try:
        with open(path, encoding="utf-8") as f:
            ex = json.load(f)
        origin = ex.get("data_origin", "unknown")
        return ex, ("CACHED EXAMPLE · sanitized from " + ("your Delta Demo account" if origin == "real"
                                                         else "SIMULATED data"))
    except (OSError, ValueError, TypeError):
        pass
    fills, sigs, _ = sim_book(cv)
    fc = fillcheck.fill_check(fills, sigs, cv)
    row = fc[fc["status"] == "matched"].iloc[0]
    ex = fillcheck.sanitized_example(row, fills[fills["order_id"] == row["order_id"]], cv)
    ex["data_origin"] = "simulated"
    return ex, "SIMULATED example"


def explained_trade(cv):
    fills, sigs, ct = sim_book(cv)
    linked = set(sigs["order_id"])
    for _, tr in ct.iloc[::-1].iterrows():
        if all(o in linked for o in tr["orders"].split(",")):
            out, err = explain.explain(tr, fills, sigs, cv, None)
            if out:
                return tr, out
    return None, None


def first_change_to(changes, level):
    for c in changes:
        if c.get("to") == level:
            return c
    return None


def step_text(i, ctx):
    """One plain-English sentence per step, for the presenter to read aloud. ctx: dict of numbers."""
    g = ctx.get
    if i == 0:
        src = {"testnet": "live BTCUSD prices from Delta Exchange", "public": "live BTCUSD prices from Delta Exchange",
               "cached": f"real BTCUSD prices from Delta Exchange saved at {g('fetched', '?')}",
               "synthetic": "SIMULATED prices (no internet and no saved data)"}.get(g("origin"), "BTCUSD prices")
        return (f"These are {src}; volatility is {g('vol_ratio', 0):.2f} times its 30-day normal, so DriftGuard "
                f"labels the market {g('regime', 'unknown')}.")
    if i == 1:
        return ("Before every trade the trader records what they intend to do — buy or sell, at what price — "
                "so we have a yardstick to judge the execution against.")
    if i == 2:
        return (f"The order filled at {g('fill', 0):,.2f} against an intended {g('signal', 0):,.2f}; on {g('btc', 0):.4f} BTC "
                f"that slippage cost {g('slip', 0):+.4f} USD before fees — anyone can check it with a calculator.")
    if i == 3:
        return (f"This trade lost {abs(g('net', 0)):.2f} USD; DriftGuard splits it into the market move, entry and exit "
                f"slippage, and fees, and the pieces add back up to the exact loss.")
    if i == 4:
        return (f"Over the previous {g('baseline_n', 20)} trades the strategy won {g('base_wr', 0):.0%}; in the last "
                f"{g('recent_n', 10)} it won only {g('recent_wr', 0):.0%}, below the {g('thr', 0):.0%} alarm line, so it is "
                f"flagged WATCH.")
    if i == 5:
        return (f"Once the slump is confirmed for several trades in a row DriftGuard cuts the size to 70% "
                f"after trade #{g('cut70', '?')}, then to 40% after trade #{g('cut40', '?')}, while a full-size paper copy keeps "
                f"trading in the background.")
    if i == 6:
        return ("Here the strategy just has three bad trades in a row and then recovers; because the slump was not "
                "confirmed, DriftGuard keeps the size at 100% and does not over-react.")
    if i == 7:
        return (f"When the paper copy proves the edge is back, size is restored step by step to 100%; throttling cut the "
                f"worst drawdown from {g('dd_full', 0):,.0f} to {g('dd_thr', 0):,.0f} USD, at the price of a smaller "
                f"final profit ({g('pnl_full', 0):,.0f} vs {g('pnl_thr', 0):,.0f} USD).")
    raise IndexError(i)


def build_context(cv, hourly_df, recent_n=10, baseline_n=20, drop=0.20, origin=None, fetched=None):
    ctx = {"recent_n": recent_n, "baseline_n": baseline_n, "origin": origin, "fetched": fetched}
    lab = regime.label(hourly_df).dropna(subset=["regime"])
    if len(lab):
        ctx.update(regime=lab.iloc[-1]["regime"], vol_ratio=float(lab.iloc[-1]["vol_ratio"]))
    _, _, ct = sim_book(cv)
    r = drift.evaluate(ct["net_pnl"], recent_n, baseline_n, drop)
    ctx.update(base_wr=r.baseline_win_rate, recent_wr=r.recent_win_rate, thr=r.threshold, status=r.status)
    _, out = explained_trade(cv)
    if out:
        ctx["net"] = out["net_pnl"]
    p = allocation.AllocParams(baseline_n=baseline_n, recent_n=recent_n, drop=drop)
    steps, ch = allocation.run(allocation.scenario("deterioration"), p)
    c70, c40 = first_change_to(ch, 0.7), first_change_to(ch, 0.4)
    ctx.update(cut70=c70 and c70["trade"], cut40=c40 and c40["trade"])
    sm = allocation.summary(steps)
    ctx.update(dd_full=sm["paper_full"]["max_drawdown"], dd_thr=sm["paper_throttled"]["max_drawdown"],
               pnl_full=sm["paper_full"]["final_pnl"], pnl_thr=sm["paper_throttled"]["final_pnl"])
    return ctx
