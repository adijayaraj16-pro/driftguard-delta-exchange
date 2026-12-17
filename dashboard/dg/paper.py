"""
Paper strategy on REAL Delta BTCUSD hourly prices. Pretend trades only: nothing is ever sent to Delta.

Strategy (simple, public, explainable): EMA(fast) vs EMA(slow) on hourly closes.
  fast above slow -> long, below -> short, always in the market; a trade closes when the signal flips.
  Signal on a closed candle; the trade fills at the NEXT candle's open (no look-ahead),
  minus an assumed slippage per side, minus taker fee per side.
P&L in USD for a fixed size (default 0.01 BTC = 10 contracts).
"""
import pandas as pd

TAKER_FEE = 0.0005      # 0.05% of notional per side (assumed taker fee)
SLIPPAGE = 0.0002       # 0.02% per side (assumed)


def ema_cross_trades(candles: pd.DataFrame, fast=12, slow=48, btc=0.01, fee=TAKER_FEE, slip=SLIPPAGE):
    d = candles[["time", "open", "close"]].sort_values("time").reset_index(drop=True).copy()
    d["ef"] = d["close"].ewm(span=fast, adjust=False).mean()
    d["es"] = d["close"].ewm(span=slow, adjust=False).mean()
    d["sig"] = (d["ef"] > d["es"]).map({True: 1, False: -1})
    trades, pos, entry, t_in = [], 0, None, None
    for i in range(slow, len(d) - 1):              # warm-up, and the last candle has no next open
        want = int(d.at[i, "sig"])
        if want == pos:
            continue
        px = float(d.at[i + 1, "open"])
        t = d.at[i + 1, "time"]
        if pos != 0:
            exit_px = px * (1 - slip * pos)            # selling a long fills a bit lower, buying back a short a bit higher
            gross = pos * (exit_px - entry) * btc
            fees = fee * btc * (entry + exit_px)
            trades.append({"open_utc": t_in, "close_utc": t, "side": "long" if pos > 0 else "short",
                           "entry": round(entry, 2), "exit": round(exit_px, 2), "btc": btc,
                           "gross_pnl": gross, "fees": fees, "net_pnl": gross - fees})
        pos = want
        entry = px * (1 + slip * pos)
        t_in = t
    open_pos = None
    if pos != 0:
        last = float(d["close"].iloc[-1])
        open_pos = {"side": "long" if pos > 0 else "short", "entry": round(entry, 2), "since_utc": t_in,
                    "unrealised": pos * (last - entry) * btc, "last": last}
    return pd.DataFrame(trades), open_pos


# =====================================================================================================
# v2 engine: one simulator used by the Passport baseline, the crash stress test and the live paper run.
# Signals on CLOSED candles only; fills at the NEXT candle's open; stops/TP/liquidation checked intrabar
# (adverse first, conservative). P&L components sum exactly to net: market + slippage - fees - funding.
# =====================================================================================================
import math as _math
from dataclasses import dataclass as _dc

import numpy as _np

from . import config as _C


def liquidation_distance(leverage, maintenance_margin):
    """ESTIMATE: fraction the price can move against an isolated position before liquidation.
    distance = 1/leverage - maintenance_margin (ignores fees and funding, so real liquidation comes earlier)."""
    return max(0.0, 1.0 / float(leverage) - float(maintenance_margin))


def liquidation_price(entry, direction, leverage, maintenance_margin):
    d = liquidation_distance(leverage, maintenance_margin)
    return entry * (1 - d) if direction > 0 else entry * (1 + d)


def funding_rates(funding_df, index_times, interval_h=8, default_8h=_C.DEFAULT_FUNDING_8H):
    """Per-bar funding rate (fraction) charged at funding timestamps; 0 elsewhere. Returns (array, is_estimate)."""
    t = pd.DatetimeIndex(index_times)
    at_funding = (t.hour % max(1, int(interval_h)) == 0) & (t.minute == 0)
    if funding_df is None or len(funding_df) == 0:
        return _np.where(at_funding, default_8h * interval_h / 8.0, 0.0), True
    f = funding_df.set_index("time")["close"].astype(float) / 100.0       # percent -> fraction
    f = f[~f.index.duplicated()].sort_index()
    vals = f.reindex(t, method="ffill").fillna(default_8h).to_numpy()
    return _np.where(at_funding, vals, 0.0), False


@_dc
class SimResult:
    trades: pd.DataFrame
    equity: pd.DataFrame
    liquidated: bool
    funding_estimate: bool
    open_position: dict | None
    wiped: bool = False


def simulate(candles: pd.DataFrame, spec, product: dict, funding_df=None, start=None, end=None,
             slippage=_C.DEFAULT_SLIPPAGE, size_mult=1.0, force_close=True):
    """Deterministic replay of a StrategySpec on candles (ascending, UTC). Indicators warm up on the
    candles before `start`; trading happens only in [start, end]."""
    d = candles.sort_values("time").reset_index(drop=True)
    n = len(d)
    cols = ["entry_time", "exit_time", "side", "contracts", "qty_btc", "entry_ref", "entry_fill", "exit_ref",
            "exit_fill", "exit_reason", "market", "slippage", "fees", "funding", "net"]
    empty = SimResult(pd.DataFrame(columns=cols), pd.DataFrame(columns=["time", "equity"]), False, funding_df is None, None)
    if n < spec.slow + 2:
        return empty
    o, h, l, c = (d[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    times = d["time"]
    ef = d["close"].ewm(span=spec.fast, adjust=False).mean().to_numpy()
    es = d["close"].ewm(span=spec.slow, adjust=False).mean().to_numpy()
    sig = _np.where(ef > es, 1, -1)
    if spec.direction == "long":
        want_arr = _np.where(sig > 0, 1, 0)
    elif spec.direction == "short":
        want_arr = _np.where(sig < 0, -1, 0)
    else:
        want_arr = sig
    fr, fest = funding_rates(funding_df, times, product.get("funding_interval_h", 8))
    cv, fee, mm = float(product["contract_value"]), float(product["taker_fee"]), float(product["maintenance_margin"])
    first = max(spec.slow, int(times.searchsorted(pd.Timestamp(start))) if start is not None else spec.slow)
    last = (int(times.searchsorted(pd.Timestamp(end), side="right")) - 1) if end is not None else n - 1
    trades, eq = [], []
    pos = 0
    realised, liquidated = 0.0, False
    day, day_trades, day_pnl = None, 0, 0.0
    cur = {}
    wiped = False
    wait_dir = 0              # after a stop/TP exit, wait for the signal to change before re-entering

    def close(i, ref, reason, slip=True):
        nonlocal pos, realised, day_pnl
        dirn, q = pos, cur["qty"]
        fill = ref * (1 - dirn * slippage) if slip else ref
        market = dirn * q * (ref - cur["entry_ref"])
        sl = dirn * q * ((fill - ref) - (cur["entry_fill"] - cur["entry_ref"]))
        fees = fee * q * (cur["entry_fill"] + fill)
        net = market + sl - fees - cur["funding"]
        trades.append({"entry_time": cur["t"], "exit_time": times.iloc[i], "side": "long" if dirn > 0 else "short",
                       "contracts": cur["contracts"], "qty_btc": q, "entry_ref": cur["entry_ref"],
                       "entry_fill": cur["entry_fill"], "exit_ref": ref, "exit_fill": fill, "exit_reason": reason,
                       "market": market, "slippage": sl, "fees": fees, "funding": cur["funding"], "net": net})
        realised += net
        day_pnl += net
        pos = 0

    for i in range(first, last + 1):
        bday = times.iloc[i].date()
        if bday != day:
            day, day_trades, day_pnl = bday, 0, 0.0
        want = int(want_arr[i - 1])                        # decided on the previous CLOSED candle
        if wait_dir and want != wait_dir:
            wait_dir = 0
        if pos != 0 and want != pos:
            close(i, o[i], "signal")
        if spec.account + realised <= 0:
            wiped = True
        if pos == 0 and want != 0 and not liquidated and not wiped and want != wait_dir:
            daily_block = spec.max_daily_loss > 0 and day_pnl <= -spec.max_daily_loss * spec.account
            if day_trades < spec.max_trades_day and not daily_block:
                base = spec.account + realised                    # size from current (realised) equity
                contracts = _math.floor(base * spec.size_pct * spec.leverage * size_mult / (o[i] * cv))
                if contracts >= 1:
                    pos = want
                    efill = o[i] * (1 + pos * slippage)
                    cur = {"t": times.iloc[i], "contracts": contracts, "qty": contracts * cv, "entry_ref": o[i],
                           "entry_fill": efill, "funding": 0.0,
                           "liq": liquidation_price(efill, pos, spec.leverage, mm),
                           "stop": efill * (1 - pos * spec.stop_loss) if spec.stop_loss > 0 else None,
                           "tp": efill * (1 + pos * spec.take_profit) if spec.exit_rule == "take_profit" else None}
                    day_trades += 1
        if pos != 0:
            cur["funding"] += pos * fr[i] * cur["qty"] * o[i]         # long pays positive funding
            adverse = l[i] if pos > 0 else h[i]
            favour = h[i] if pos > 0 else l[i]
            hits = []
            if (pos > 0 and adverse <= cur["liq"]) or (pos < 0 and adverse >= cur["liq"]):
                hits.append(("liquidation", cur["liq"]))
            if cur["stop"] is not None and ((pos > 0 and adverse <= cur["stop"]) or (pos < 0 and adverse >= cur["stop"])):
                hits.append(("stop", cur["stop"]))
            if hits:   # the level nearer to entry is reached first
                reason, lvl = min(hits, key=lambda x: abs(x[1] - cur["entry_fill"]))
                if reason == "liquidation":
                    liquidated = True
                wait_dir = pos
                close(i, lvl, reason, slip=reason != "liquidation")
            elif cur["tp"] is not None and ((pos > 0 and favour >= cur["tp"]) or (pos < 0 and favour <= cur["tp"])):
                wait_dir = pos
                close(i, cur["tp"], "take_profit")
        unreal = pos * cur["qty"] * (c[i] - cur["entry_fill"]) - cur["funding"] if pos != 0 else 0.0
        eq.append({"time": times.iloc[i], "equity": spec.account + realised + unreal})
    open_pos = None
    if pos != 0:
        if force_close:
            close(last, c[last], "end_of_window")
            eq[-1]["equity"] = spec.account + realised
        else:
            open_pos = {"side": "long" if pos > 0 else "short", "entry": cur["entry_fill"], "since": cur["t"],
                        "contracts": cur["contracts"], "unrealised": pos * cur["qty"] * (c[last] - cur["entry_fill"]) - cur["funding"],
                        "liq": cur["liq"], "stop": cur["stop"]}
    return SimResult(pd.DataFrame(trades, columns=cols), pd.DataFrame(eq), liquidated, fest, open_pos,
                     wiped or (spec.account + realised) <= 0)


def max_drawdown(equity):
    e = pd.Series(equity, dtype=float)
    if e.empty:
        return 0.0
    peak = e.cummax()
    return float(((peak - e) / peak.where(peak > 0, _np.nan)).max() or 0.0)
