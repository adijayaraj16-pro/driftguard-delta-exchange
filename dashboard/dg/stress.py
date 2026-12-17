"""Crash stress test: RISK stress test on the worst windows in the available real data. Not a backtest, not a prediction."""
import math

import numpy as np
import pandas as pd

from . import config as C
from .paper import max_drawdown, simulate
from dg.labels import fmt


def find_windows(history: pd.DataFrame, n=C.STRESS_WINDOWS, days=C.STRESS_WINDOW_DAYS, warmup_h=C.STRESS_WARMUP_H):
    """Non-overlapping windows with the largest peak-to-trough drop or rally (abs), scanned daily."""
    h = history.sort_values("time").reset_index(drop=True)
    w = days * 24
    if len(h) < w + warmup_h:
        return []
    close = h["close"].to_numpy(float)
    hi, lo = h["high"].to_numpy(float), h["low"].to_numpy(float)
    cands = []
    for s in range(warmup_h, len(h) - w, 24):
        seg_hi, seg_lo = hi[s:s + w], lo[s:s + w]
        start_px = close[s - 1]
        run_max = np.maximum.accumulate(np.r_[start_px, seg_hi])
        drop = float(((run_max[1:] - seg_lo) / run_max[1:]).max())
        run_min = np.minimum.accumulate(np.r_[start_px, seg_lo])
        rally = float(((seg_hi - run_min[1:]) / run_min[1:]).max())
        move = close[s + w - 1] / start_px - 1
        cands.append((max(drop, rally), s, drop, rally, move))
    cands.sort(reverse=True)
    chosen = []
    for score, s, drop, rally, move in cands:
        if all(abs(s - c["i"]) >= w for c in chosen):
            t0, t1 = h["time"].iloc[s], h["time"].iloc[s + w - 1]
            kind = "drop" if drop >= rally else "rally"
            name = (f"{t0:%d %b %Y} - {t1:%d %b}: BTC fell up to {fmt(drop, '.0%')}, rose up to {fmt(rally, '.0%')} "
                    f"(net {fmt(move, '+.0%')})")
            chosen.append({"i": s, "start": t0, "end": t1, "name": name, "kind": kind, "drop": drop, "rally": rally,
                           "net_move": move})
        if len(chosen) >= n:
            break
    return sorted(chosen, key=lambda c: c["start"])


def _bs(spot, k, t_years, vol, kind):
    if t_years <= 0 or vol <= 0:
        return max(0.0, spot - k) if kind == "call" else max(0.0, k - spot)
    d1 = (math.log(spot / k) + 0.5 * vol * vol * t_years) / (vol * math.sqrt(t_years))
    d2 = d1 - vol * math.sqrt(t_years)
    N = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))  # noqa: E731
    return spot * N(d1) - k * N(d2) if kind == "call" else k * N(-d2) - spot * N(-d1)


def option_legs(o, s0):
    """[(kind, sign, strike)] for the structure; sign -1 = sold, +1 = bought."""
    if o.structure == "short_strangle":
        legs = [("call", -1, s0 * (1 + o.strike_offset)), ("put", -1, s0 * (1 - o.strike_offset))]
        if o.hedge_offset > 0:
            legs += [("call", 1, s0 * (1 + o.strike_offset + o.hedge_offset)), ("put", 1, s0 * (1 - o.strike_offset - o.hedge_offset))]
        return legs
    if o.structure == "iron_condor":
        hw = o.hedge_offset or 0.05
        return [("call", -1, s0 * (1 + o.strike_offset)), ("put", -1, s0 * (1 - o.strike_offset)),
                ("call", 1, s0 * (1 + o.strike_offset + hw)), ("put", 1, s0 * (1 - o.strike_offset - hw))]
    if o.structure == "single":
        return [(o.kind, -1 if o.side == "sell" else 1, s0 * (1 + (o.strike_offset if o.kind == "call" else -o.strike_offset)))]
    return []


def options_today(spec, chain, now=None, shocks=(-0.20, -0.10, 0.10, 0.20), cv=0.001):
    """The structure priced on Delta's live option chain: real listed contracts, mark prices and mark IV (REAL);
    instant-shock P&L re-priced with Black-Scholes at each leg's own IV (ESTIMATE). None if no chain."""
    o = spec.options
    if o.structure == "none" or chain is None or len(chain) == 0:
        return None
    from .data import pick_option
    spot = float(chain["spot"].iloc[0])
    now = pd.Timestamp.now(tz="UTC") if now is None else now
    legs = []
    for kind, sgn, k in option_legs(o, spot):
        c = pick_option(chain, kind, k, o.expiry_days, now)
        if c is None:
            return None
        legs.append({"symbol": c["symbol"], "kind": kind, "side": "sell" if sgn < 0 else "buy", "sign": sgn,
                     "strike": c["strike"], "expiry": c["expiry"], "mark": c["mark_price"], "iv": c["mark_iv"],
                     "t": max(1e-6, (c["expiry"] - now).total_seconds() / (365 * 86400))})
    q = o.contracts * cv
    premium = -sum(l["sign"] * l["mark"] for l in legs) * q          # >0 = collected
    def value(px):
        return sum(l["sign"] * _bs(px, l["strike"], l["t"], l["iv"], l["kind"]) for l in legs)
    v0 = value(spot)
    shock = []
    for m in shocks:
        pnl = q * (value(spot * (1 + m)) - v0)
        if o.max_loss_cap > 0:
            pnl = max(pnl, -o.max_loss_cap * spec.account)
        shock.append({"move": m, "pnl": pnl})
    expiry_pnl = {m: q * sum(l["sign"] * (max(0.0, spot * (1 + m) - l["strike"]) if l["kind"] == "call"
                                          else max(0.0, l["strike"] - spot * (1 + m))) for l in legs) + premium
                  for m in shocks}
    return {"spot": spot, "legs": legs, "premium": premium, "shock": shock, "expiry_pnl": expiry_pnl,
            "avg_iv": float(np.mean([l["iv"] for l in legs]))}


def options_window(spec, seg: pd.DataFrame, pre: pd.DataFrame, cv=0.001, iv_ratio=1.0):
    """SIMULATED/ESTIMATE option P&L path: sell at window start, mark with Black-Scholes at realised vol."""
    o = spec.options
    if o.structure == "none" or seg.empty:
        return None
    bars_per_year = 365 * 86400 / max(60.0, float(pre["time"].diff().dt.total_seconds().median())) if len(pre) > 2 else 24 * 365
    vol = float(np.log(pre["close"]).diff().std() * np.sqrt(bars_per_year)) if len(pre) > 48 else 0.6
    vol *= iv_ratio     # implied vol is usually above realised; ratio measured on today's Delta chain
    s0 = float(seg["close"].iloc[0])
    legs = option_legs(o, s0)
    q = o.contracts * cv
    T = o.expiry_days / 365.0
    t0 = seg["time"].iloc[0]
    def value(spot, t):
        tl = max(0.0, T - (t - t0).total_seconds() / (365 * 86400))
        return sum(sgn * _bs(spot, k, tl, vol, kind) for kind, sgn, k in legs)
    v0 = value(s0, t0)
    pnl = np.array([q * (value(float(px), t) - v0) for px, t in zip(seg["close"], seg["time"])])
    if o.max_loss_cap > 0:
        pnl = np.maximum(pnl, -o.max_loss_cap * spec.account)
    return {"pnl": float(pnl[-1]), "worst": float(pnl.min()), "premium": float(-v0 * q), "vol_used": vol}


def replay(history: pd.DataFrame, spec, product, funding_df=None, windows=None, progress=None, iv_ratio=1.0,
           native=None):
    """Windows are found on hourly `history`. If `native` candles (the strategy's own timeframe) cover a window,
    that window is replayed on them; otherwise on the hourly candles. Row field `resolution` says which."""
    h = history.sort_values("time").reset_index(drop=True)
    windows = windows if windows is not None else find_windows(h)
    nat = None if native is None else native.sort_values("time").reset_index(drop=True)
    rows = []
    for k, wdw in enumerate(windows):
        w0 = wdw["start"] - pd.Timedelta(hours=C.STRESS_WARMUP_H)
        w1 = wdw["start"] + pd.Timedelta(days=C.STRESS_WINDOW_DAYS)
        src, res = h, "1h"
        if nat is not None:
            m = nat[(nat["time"] >= wdw["start"]) & (nat["time"] < w1)]
            full = len(m) and m["time"].min() <= wdw["start"] + pd.Timedelta(hours=1) and m["time"].max() >= w1 - pd.Timedelta(hours=2)
            if full and (nat["time"] <= w0 + pd.Timedelta(hours=24)).any():
                src, res = nat, spec.timeframe
        seg = src[(src["time"] >= w0) & (src["time"] < w1)]
        r = simulate(seg, spec, product, funding_df, start=wdw["start"], end=wdw["end"] if res == "1h" else w1 - pd.Timedelta(seconds=1))
        t = r.trades
        eq = r.equity["equity"] if len(r.equity) else pd.Series([spec.account])
        row = {"resolution": res, "event": wdw["name"], "start": wdw["start"], "end": wdw["end"], "pnl": float(t["net"].sum()) if len(t) else 0.0,
               "max_drawdown": max_drawdown(pd.concat([pd.Series([spec.account]), eq])), "trades": len(t),
               "fees": float(t["fees"].sum()) if len(t) else 0.0, "funding": float(t["funding"].sum()) if len(t) else 0.0,
               "liquidated": bool(r.liquidated), "worst_trade": float(t["net"].min()) if len(t) else 0.0,
               "equity": r.equity, "funding_estimate": r.funding_estimate}
        opt = options_window(spec, h[(h["time"] >= wdw["start"]) & (h["time"] < w1)], h[(h["time"] >= w0) & (h["time"] < wdw["start"])],
                             product["contract_value"], iv_ratio)
        if opt:
            row["options_pnl"], row["options_worst"] = opt["pnl"], opt["worst"]
            row["options_vol"], row["options_premium"] = opt["vol_used"], opt["premium"]
            row["pnl"] += opt["pnl"]
            row["max_drawdown"] = max(row["max_drawdown"], -opt["worst"] / spec.account)
        rows.append(row)
        if progress:
            progress((k + 1) / max(1, len(windows)))
    return rows


def strength_score(rows, account):
    """100 - (40*dd_term + 30*loss_event_share + 30*fee_loss_term), terms in [0,1], clamped to [0,100].
    dd_term = min(worst drawdown / 30%, 1) (1 if any liquidation); loss_event_share = losing events / events;
    fee_loss_term = min(fees+funding paid / (|total P&L| + fees+funding paid), 1). Heuristic thresholds."""
    if not rows:
        return {"score": None, "dd_term": None, "loss_event_share": None, "fee_loss_term": None, "events": 0}
    worst_dd = max(r["max_drawdown"] for r in rows)
    dd_term = 1.0 if any(r["liquidated"] for r in rows) else min(worst_dd / C.SCORE_DD_CAP, 1.0)
    loss_share = sum(1 for r in rows if r["pnl"] < 0) / len(rows)
    cost = sum(r["fees"] + max(r["funding"], 0.0) for r in rows)
    total = abs(sum(r["pnl"] for r in rows))
    fee_term = min(cost / (total + cost), C.SCORE_COST_CAP) if (total + cost) > 0 else 0.0
    score = max(0.0, min(100.0, 100 - (40 * dd_term + 30 * loss_share + 30 * fee_term)))
    return {"score": round(score, 1), "dd_term": dd_term, "loss_event_share": loss_share, "fee_loss_term": fee_term,
            "worst_drawdown": worst_dd, "events": len(rows), "costs": cost, "abs_total_pnl": total}


def one_liner(r):
    if r["liquidated"]:
        return f"{r['event']}: LIQUIDATED. The position was force-closed."
    verdict = "made" if r["pnl"] >= 0 else "lost"
    return (f"{r['event']}: strategy {verdict} {fmt(abs(r['pnl']), ',.0f')} USD over {r['trades']} trades, "
            f"worst drawdown {fmt(r['max_drawdown'], '.1%')}, fees {fmt(r['fees'], ',.0f')} USD.")


def iv_to_realised(chain, history, days=14):
    """Today's at-the-money implied vol on Delta (REAL) divided by recent realised vol of BTC (REAL prices).
    Used to scale historical realised vol into an implied-vol estimate. Returns (ratio, atm_iv, rv) or None."""
    if chain is None or len(chain) == 0 or history is None or len(history) < days * 24:
        return None
    spot = float(chain["spot"].iloc[0])
    now = pd.Timestamp.now(tz="UTC")
    c = chain[(chain["expiry"] > now + pd.Timedelta(days=2)) & (chain["mark_iv"] > 0)].copy()
    if c.empty:
        return None
    c = c[c["expiry"] == c["expiry"].min()]
    atm = float(c.loc[(c["strike"] - spot).abs().nsmallest(2).index, "mark_iv"].mean())
    rv = float(np.log(history["close"].tail(days * 24)).diff().std() * np.sqrt(24 * 365))
    if rv <= 0:
        return None
    return float(np.clip(atm / rv, 0.5, 3.0)), atm, rv
