"""
Order actions: resize, hedge and block, prepared as Delta order tickets.

DriftGuard builds the exact request Delta's order endpoint takes (docs.delta.exchange, "Place order") and shows it
ready to send. This module has no network code: sending happens only in order_send.py, on the trader's click, to the Demo testnet. The pre-trade gate
decides ALLOW / RESIZE / BLOCK for a new order before it goes out.
"""
import math
import uuid

import numpy as np
import pandas as pd

from . import config as C
from .paper import liquidation_distance
from dg.labels import fmt

ORDER_ENDPOINT = "/v2/orders"          # Delta: place order (POST, signed). Sent only by the trader.
Z = {0.95: 1.645, 0.99: 2.326}


def ticket(symbol, side, size, order_type="market_order", limit_price=None, reduce_only=False, why=""):
    """Request body for Delta's place-order endpoint. size = contracts (integer)."""
    body = {"product_symbol": symbol, "size": int(size), "side": side, "order_type": order_type,
            "reduce_only": bool(reduce_only), "client_order_id": f"dg-{uuid.uuid4().hex[:12]}"}
    if order_type == "limit_order" and limit_price is not None:
        body["limit_price"] = f"{fmt(limit_price, '.1f')}"
        body["time_in_force"] = "gtc"
    return {"endpoint": ORDER_ENDPOINT, "verb": "post", "body": body, "why": why}


def vol_per_hour(candles: pd.DataFrame, lookback_h=24 * 14):
    c = candles.sort_values("time").tail(lookback_h + 1)
    step_h = max(1 / 60, float(c["time"].diff().dt.total_seconds().median()) / 3600) if len(c) > 2 else 1.0
    r = np.log(c["close"].astype(float)).diff().dropna()
    return float(r.std() / math.sqrt(step_h)) if len(r) > 5 else 0.01


def risk(position, product, candles, horizon_h=12, conf=0.99):
    """Estimated loss over the horizon at the given confidence (ESTIMATE, normal moves on realised vol)."""
    vol_h = vol_per_hour(candles)
    move = Z.get(conf, 2.326) * vol_h * math.sqrt(horizon_h)
    px = float(position["price"])
    notional = position["contracts"] * product["contract_value"] * px
    ld = liquidation_distance(position["leverage"], product["maintenance_margin"])
    margin = notional / position["leverage"]
    loss = min(notional * move, margin) if move >= ld else notional * move
    return {"vol_h": vol_h, "move": move, "notional": notional, "loss": loss, "liq_distance": ld,
            "liq_hit": move >= ld, "margin": margin, "horizon_h": horizon_h, "conf": conf}


def guard(position, product, candles, account, risk_limit_pct, drift_state="HEALTHY", chain=None,
          horizon_h=12, conf=0.99):
    """Position guard: decide OK / RESIZE (+ optional HEDGE) for an open position. Returns a decision dict with
    order tickets ready to send. Pure function of its inputs."""
    r = risk(position, product, candles, horizon_h, conf)
    limit = risk_limit_pct * account
    ladder = {"WATCH": C.LADDER[1], "ALERT": C.LADDER[2]}.get(drift_state, 1.0)
    n = int(position["contracts"])
    reasons, tickets = [], []
    keep_risk = n if r["loss"] <= 0 else int(n * min(1.0, limit / r["loss"]))
    keep = min(keep_risk, int(n * ladder))
    if r["loss"] > limit:
        reasons.append(f"Estimated {fmt(conf, '.0%')} loss over {horizon_h} h is {fmt(r['loss'], ',.0f')} USD, above your limit of "
                       f"{fmt(limit, ',.0f')} USD ({fmt(risk_limit_pct, '.1%')} of {fmt(account, ',.0f')}).")
    if r["liq_hit"]:
        reasons.append(f"A {fmt(r['move'], '.1%')} move would reach liquidation ({fmt(r['liq_distance'], '.1%')} away at "
                       f"{fmt(position['leverage'], 'g')}x).")
    if ladder < 1:
        reasons.append(f"Drift watch says {drift_state}: size ladder is {fmt(ladder, '.0%')}.")
    action = "OK"
    close_side = "sell" if position["side"] == "long" else "buy"
    if keep < n:
        action = "RESIZE"
        tickets.append(ticket(product["symbol"], close_side, n - keep, reduce_only=True,
                              why=f"Cut {n} -> {keep} contracts (reduce-only, cannot open a new position)."))
    hedge = None
    if action == "RESIZE" and chain is not None and len(chain):
        from .data import pick_option
        kind = "put" if position["side"] == "long" else "call"
        k = r_price = float(position["price"])
        k = r_price * (1 - r["move"]) if kind == "put" else r_price * (1 + r["move"])
        c = pick_option(chain, kind, k, max(1.0, horizon_h / 24), pd.Timestamp.now(tz="UTC"))
        if c is not None:
            qty = keep                                          # protect what is kept (same 0.001 BTC per contract)
            hedge = {"symbol": c["symbol"], "strike": c["strike"], "mark": c["mark_price"], "iv": c["mark_iv"],
                     "contracts": qty, "cost": qty * product["contract_value"] * c["mark_price"],
                     "ticket": ticket(c["symbol"], "buy", qty, "limit_order", c["ask"] or c["mark_price"],
                                      why=f"Alternative: keep {keep} contracts and buy {kind}s at {fmt(c['strike'], ',.0f')} "
                                          f"to cap the loss.")}
    if not reasons:
        reasons.append(f"Estimated {fmt(conf, '.0%')} loss over {horizon_h} h is {fmt(r['loss'], ',.0f')} USD, inside your limit of "
                       f"{fmt(limit, ',.0f')} USD. No action.")
    after = dict(position, contracts=keep)
    return {"action": action, "keep": keep, "risk": r, "limit": limit, "reasons": reasons, "tickets": tickets,
            "hedge": hedge, "risk_after": risk(after, product, candles, horizon_h, conf) if keep else None}


def gate(new_order, position, product, candles, account, risk_limit_pct, drift_state="HEALTHY", daily_loss=0.0,
         max_daily_loss_pct=0.0, horizon_h=12, conf=0.99):
    """Pre-trade gate for a NEW order: ALLOW, RESIZE (largest size that fits) or BLOCK, with the reason."""
    side = "long" if new_order["side"] == "buy" else "short"
    cur = position or {"side": side, "contracts": 0, "price": new_order["price"], "leverage": new_order["leverage"]}
    reduces = cur["contracts"] > 0 and cur["side"] != side
    if reduces:
        return {"decision": "ALLOW", "size": new_order["contracts"], "reason": "Reduces an open position: always allowed.",
                "ticket": ticket(product["symbol"], new_order["side"], new_order["contracts"], reduce_only=True)}
    if drift_state == "ALERT":
        return {"decision": "BLOCK", "size": 0, "reason": "Drift watch is ALERT: no new risk until the shadow copy "
                                                           "recovers. Only reduce-only orders pass.", "ticket": None}
    if max_daily_loss_pct > 0 and daily_loss >= max_daily_loss_pct * account:
        return {"decision": "BLOCK", "size": 0, "reason": f"Daily loss limit reached ({fmt(daily_loss, ',.0f')} USD).",
                "ticket": None}
    limit = risk_limit_pct * account
    unit = risk({"side": side, "contracts": 1, "price": new_order["price"], "leverage": new_order["leverage"]},
                product, candles, horizon_h, conf)["loss"]
    held = risk(dict(cur, contracts=cur["contracts"]), product, candles, horizon_h, conf)["loss"] if cur["contracts"] else 0.0
    room = max(0, int((limit - held) / unit)) if unit > 0 else new_order["contracts"]
    ladder = C.LADDER[1] if drift_state == "WATCH" else 1.0
    allowed = min(new_order["contracts"], int(room), int(new_order["contracts"] * ladder) if ladder < 1 else new_order["contracts"])
    if allowed <= 0:
        return {"decision": "BLOCK", "size": 0, "reason": f"Your open risk already uses the {fmt(limit, ',.0f')} USD limit.",
                "ticket": None}
    if allowed < new_order["contracts"]:
        why = (f"Drift watch is WATCH: size ladder {fmt(ladder, '.0%')}." if ladder < 1 and allowed == int(new_order['contracts'] * ladder)
               else f"Only {allowed} contracts fit inside the {fmt(limit, ',.0f')} USD risk limit.")
        return {"decision": "RESIZE", "size": allowed, "reason": why,
                "ticket": ticket(product["symbol"], new_order["side"], allowed, why=why)}
    return {"decision": "ALLOW", "size": allowed, "reason": "Fits your risk limit and drift state.",
            "ticket": ticket(product["symbol"], new_order["side"], allowed)}
