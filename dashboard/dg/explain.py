"""
Loss Explainer for one closed BTCUSD perpetual round trip (one entry order, one exit order).

  price move at intended prices = dir x (exit_signal - entry_signal) x BTC
  entry slippage                = -slippage_cost(entry side, entry_signal, entry_fill, BTC)
  exit slippage                 = -slippage_cost(exit side,  exit_signal,  exit_fill,  BTC)
  fees                          = -commissions of the trade's fills
  funding                       = funding paid/received while open, when available
  These add up to net P&L exactly (price move + slippages = gross P&L by construction).
  A missing signal falls back to the fill price for that leg (its slippage shows as 0 and is flagged).
"""
import pandas as pd

from .fillcheck import slippage_cost


def _vwap(g):
    return float((g["price"] * g["size"]).sum() / g["size"].sum())


def explain(trade, fills: pd.DataFrame, signals: pd.DataFrame, contract_value, funding=None):
    orders = str(trade["orders"]).split(",")
    f = fills[fills["order_id"].isin(orders)].sort_values("created_at")
    if f.empty:
        return None, "no fills found for this trade"
    entry_side = f.iloc[0]["side"]
    exit_side = "sell" if entry_side == "buy" else "buy"
    ent, ext = f[f["side"] == entry_side], f[f["side"] == exit_side]
    if ent["order_id"].nunique() != 1 or ext["order_id"].nunique() != 1:
        return None, "explainer supports one entry order and one exit order per trade"
    if abs(ent["size"].sum() - ext["size"].sum()) > 1e-9:
        return None, "entry and exit quantities differ (position flip); not explained"
    q = float(ent["size"].sum() * contract_value)
    d = 1 if entry_side == "buy" else -1
    e_fill, x_fill = _vwap(ent), _vwap(ext)
    sig = signals.dropna(subset=["order_id"]).set_index("order_id")["intended_price"] if len(signals) else pd.Series(dtype=float)
    e_id, x_id = ent["order_id"].iloc[0], ext["order_id"].iloc[0]
    e_sig, x_sig = sig.get(e_id), sig.get(x_id)
    flags = []
    if e_sig is None:
        flags.append("no entry signal recorded: entry slippage unknown (shown as 0)")
    if x_sig is None:
        flags.append("no exit signal recorded: exit slippage unknown (shown as 0)")
    e_ref = e_sig if e_sig is not None else e_fill
    x_ref = x_sig if x_sig is not None else x_fill
    comps = [
        ("Price move at intended prices", d * (x_ref - e_ref) * q,
         f"{'+' if d > 0 else '-'}({x_ref:,.1f} - {e_ref:,.1f}) x {q:.4f} BTC"),
        ("Entry slippage", -slippage_cost(entry_side, e_ref, e_fill, q),
         f"{entry_side}: signal {e_ref:,.1f} vs fill {e_fill:,.2f}"),
        ("Exit slippage", -slippage_cost(exit_side, x_ref, x_fill, q),
         f"{exit_side}: signal {x_ref:,.1f} vs fill {x_fill:,.2f}"),
        ("Fees", -float(f["commission"].sum()), f"{len(f)} fill(s)"),
    ]
    if funding is None:
        flags.append("funding: not available")
        comps.append(("Funding", 0.0, "not available"))
    else:
        comps.append(("Funding", float(funding), "from wallet funding transactions"))
    df = pd.DataFrame(comps, columns=["component", "usd", "how"])
    total = float(df["usd"].sum())
    net = float(trade["net_pnl"]) + (float(funding) if funding is not None else 0.0)
    return {"table": df, "sum": total, "net_pnl": net, "residual": net - total, "flags": flags,
            "qty_btc": q, "entry_fill": e_fill, "exit_fill": x_fill, "direction": "long" if d > 0 else "short"}, None


def funding_for(transactions, symbol, start, end):
    """Sum funding cash flows for symbol between start and end. None when the data can't be read reliably."""
    if transactions is None:
        return None
    try:
        tot, seen = 0.0, False
        for t in transactions:
            if "funding" not in str(t.get("transaction_type", "")):
                continue
            sym = (t.get("product") or {}).get("symbol") if isinstance(t.get("product"), dict) else t.get("product_symbol")
            if sym not in (None, symbol):
                continue
            ts = pd.Timestamp(t["created_at"])
            ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts
            if start <= ts <= end:
                tot += float(t["amount"])
                seen = True
        return tot if seen else 0.0
    except (KeyError, TypeError, ValueError):
        return None
