"""Dial feedback (plain-language trade-offs, ESTIMATE) and pre-flight rules (warn only, never block)."""
import numpy as np
import pandas as pd

from . import config as C
from .paper import liquidation_distance
from dg.labels import fmt


def daily_range(candles: pd.DataFrame, days=30):
    """Average daily high-low range as a fraction of price over the last `days` days."""
    if candles is None or candles.empty:
        return None
    d = candles.set_index("time").resample("1D").agg({"high": "max", "low": "min", "close": "last"}).dropna().tail(days)
    if d.empty:
        return None
    return float(((d["high"] - d["low"]) / d["close"]).mean())


def fee_drag(trades_per_day, taker_fee, notional, avg_win):
    """Round-trip fees per day as a share of one average win."""
    rt = 2 * taker_fee * notional
    if avg_win is None or avg_win <= 0:
        return None, rt
    return trades_per_day * rt / avg_win, rt


def dial_feedback(spec, product, candles=None, baseline=None):
    """Returns list of {title, text, value, badge, formula}."""
    out = []
    mm = product["maintenance_margin"]
    ld = liquidation_distance(spec.leverage, mm)
    out.append({"title": "Liquidation distance", "value": ld, "badge": "ESTIMATE",
                "text": f"At {fmt(spec.leverage, 'g')}x, a move of about {fmt(ld, '.1%')} against you liquidates the position.",
                "formula": f"1 / leverage - maintenance margin = 1/{fmt(spec.leverage, 'g')} - {fmt(mm, '.2%')} = {fmt(ld, '.2%')} "
                           "(ignores fees and funding, so real liquidation comes a little earlier)"})
    rng = daily_range(candles)
    if rng and spec.stop_loss > 0:
        ratio = spec.stop_loss / rng
        word = "tight: normal daily swings can hit it" if ratio < 0.5 else ("wide" if ratio > 1.5 else "in line with")
        out.append({"title": "Stop vs normal daily range", "value": ratio, "badge": "ESTIMATE",
                    "text": f"Your {fmt(spec.stop_loss, '.1%')} stop is {fmt(ratio, '.1f')}x BTC's normal daily range ({fmt(rng, '.1%')}): {word}.",
                    "formula": "stop % / average(daily high - daily low) / close, last 30 days"})
    if baseline is not None and baseline.get("trades", 0) > 0:
        fd, rt = fee_drag(baseline["trades_per_day"], product["taker_fee"], spec.notional, baseline.get("avg_win"))
        out.append({"title": "Fee drag", "value": fd, "badge": "ESTIMATE",
                    "text": (f"About {fmt(baseline['trades_per_day'], '.1f')} trades/day x {fmt(rt, ',.2f')} USD round-trip fees "
                             + (f"= {fmt(fd, '.0%')} of one average win every day." if fd is not None else "(no winning trades yet).")),
                    "formula": "trades per day x 2 x taker fee x notional / average win"})
    out.append({"title": "Position size", "value": spec.notional, "badge": "ESTIMATE",
                "text": f"{fmt(spec.size_pct, '.0%')} of {fmt(spec.account, ',.0f')} USD as margin x {fmt(spec.leverage, 'g')}x = "
                        f"{fmt(spec.notional, ',.0f')} USD of BTC exposure per trade.",
                "formula": "account x size % x leverage"})
    risk = spec.notional * (min(spec.stop_loss, ld) if spec.stop_loss > 0 else ld) / spec.account
    out.append({"title": "Risk per trade", "value": risk, "badge": "ESTIMATE",
                "text": f"If the stop (or liquidation) is hit, one trade loses about {fmt(risk, '.1%')} of the account.",
                "formula": "notional x min(stop %, liquidation distance) / account"})
    return out


def preflight(spec, product, baseline=None):
    """Five rules. Each returns {id, text}. Warn only."""
    w = []
    ld = liquidation_distance(spec.leverage, product["maintenance_margin"])
    if spec.leverage >= 10 and (spec.stop_loss == 0 or spec.stop_loss >= ld):
        w.append({"id": "liq_before_stop",
                  "text": f"Liquidation ({fmt(ld, '.1%')} away at {fmt(spec.leverage, 'g')}x) comes before your stop "
                          f"({'none' if spec.stop_loss == 0 else f'{fmt(spec.stop_loss, '.1%')}'}). The exchange would close you first."})
    o = spec.options
    if o.structure in ("short_strangle",) or (o.structure == "single" and o.side == "sell"):
        if o.hedge_offset <= 0 and o.max_loss_cap <= 0:
            w.append({"id": "naked_short_options",
                      "text": "Short options with no hedge and no max-loss: a big move can lose far more than the premium collected. "
                              "Expiry risk: losses can jump in the last hours before expiry."})
    risk_usd = spec.notional * (min(spec.stop_loss, ld) if spec.stop_loss > 0 else ld)
    if spec.max_daily_loss == 0 and spec.notional >= spec.account * 2:
        w.append({"id": "no_daily_limit",
                  "text": f"Large size ({fmt(spec.notional, ',.0f')} USD exposure) with no daily loss limit. One bad day has no ceiling."})
    if baseline is not None and spec.timeframe in ("5m", "15m"):
        fs = baseline.get("fee_share")
        if fs is not None and fs >= C.FEE_SHARE_WARN:
            w.append({"id": "fees_eat_profit",
                      "text": f"Short timeframe ({spec.timeframe}) and fees+funding take {fmt(fs, '.0%')} of gross profit."})
    if risk_usd / spec.account > C.RISK_PER_TRADE_WARN:
        w.append({"id": "risk_per_trade",
                  "text": f"Each trade risks about {fmt(risk_usd / spec.account, '.1%')} of the account "
                          f"(above the {fmt(C.RISK_PER_TRADE_WARN, '.0%')} guide many traders use)."})
    return w
