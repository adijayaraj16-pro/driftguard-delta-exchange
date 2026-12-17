"""Fill Check: dedupe partial fills, quantity-weighted average price, BTC size, slippage vs signal."""
import pandas as pd

NO_SIGNAL = "No signal recorded"


def fills_frame(raw):
    """Delta /v2/fills rows -> typed, de-duplicated DataFrame (oldest first)."""
    cols = ["id", "order_id", "product_symbol", "side", "size", "price", "created_at", "commission", "role"]
    if not raw:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(raw)
    for c in cols:
        if c not in df:
            df[c] = None
    df = df[cols].copy()
    df["order_id"] = df["order_id"].astype(str)
    df["side"] = df["side"].astype(str).str.lower()
    df["size"] = pd.to_numeric(df["size"], errors="coerce")
    df["price"] = pd.to_numeric(df["price"], errors="coerce")
    df["commission"] = pd.to_numeric(df["commission"], errors="coerce").fillna(0.0)
    df["created_at"] = pd.to_datetime(df["created_at"], utc=True, errors="coerce")
    df = df.dropna(subset=["size", "price", "created_at"])
    key = df["id"].astype(str).where(df["id"].notna(),
                                     df["order_id"] + "|" + df["created_at"].astype(str) + "|" + df["price"].astype(str) + "|" + df["size"].astype(str))
    df = df.assign(_k=key).drop_duplicates("_k").drop(columns="_k")
    return df.sort_values("created_at").reset_index(drop=True)


def order_summary(fills: pd.DataFrame, contract_value):
    """One row per order: contracts, BTC, VWAP across partial fills, fees."""
    if contract_value is None or not contract_value > 0:
        raise ValueError("contract multiplier not verified; cannot convert contracts to BTC")
    rows = []
    for oid, g in fills.groupby("order_id", sort=False):
        qty = g["size"].sum()
        rows.append({"order_id": oid, "symbol": ",".join(sorted(set(g["product_symbol"]))),
                     "side": ",".join(sorted(set(g["side"]))), "fills": len(g), "contracts": qty,
                     "btc": qty * contract_value, "avg_fill_price": (g["price"] * g["size"]).sum() / qty,
                     "fees": g["commission"].sum(), "first_fill_utc": g["created_at"].min(),
                     "last_fill_utc": g["created_at"].max()})
    return pd.DataFrame(rows)


def slippage_cost(side, signal_price, fill_price, btc):
    """USD cost before fees. Positive = paid away, negative = saving."""
    side = side.lower()
    if side == "buy":
        return (fill_price - signal_price) * btc
    if side == "sell":
        return (signal_price - fill_price) * btc
    raise ValueError(f"unknown side {side}")


def fill_check(fills: pd.DataFrame, signals: pd.DataFrame, contract_value):
    orders = order_summary(fills, contract_value)
    if orders.empty:
        return orders
    linked = signals.dropna(subset=["order_id"]).set_index("order_id") if len(signals) else pd.DataFrame()
    out = []
    for _, o in orders.iterrows():
        r = o.to_dict()
        if len(linked) and o["order_id"] in linked.index:
            s = linked.loc[o["order_id"]]
            r.update(signal_id=int(s["id"]), strategy=s["strategy"], signal_price=s["intended_price"],
                     signal_utc=s["created_utc"],
                     slippage_per_btc=(o["avg_fill_price"] - s["intended_price"]) * (1 if o["side"] == "buy" else -1),
                     slippage_cost=slippage_cost(o["side"], s["intended_price"], o["avg_fill_price"], o["btc"]),
                     status="matched")
        else:
            r.update(signal_id=None, strategy=None, signal_price=None, signal_utc=None,
                     slippage_per_btc=None, slippage_cost=None, status=NO_SIGNAL)
        out.append(r)
    return pd.DataFrame(out).sort_values("first_fill_utc", ascending=False).reset_index(drop=True)


def sanitized_example(order_row, order_fills: pd.DataFrame, contract_value):
    """Matched Fill Check example with no ids, keys or account data, for offline replay."""
    return {"label": "CACHED EXAMPLE (sanitized)", "symbol": order_row["symbol"], "side": order_row["side"],
            "contract_value_btc": contract_value, "signal_price": float(order_row["signal_price"]),
            "signal_utc": pd.Timestamp(order_row["signal_utc"]).isoformat(),
            "fills": [{"price": float(p), "contracts": float(s), "time_utc": pd.Timestamp(t).isoformat()}
                      for p, s, t in order_fills[["price", "size", "created_at"]].itertuples(index=False)],
            "avg_fill_price": float(order_row["avg_fill_price"]), "btc": float(order_row["btc"]),
            "slippage_cost_usd": float(order_row["slippage_cost"])}


def replay_example(ex):
    """Recompute an example from its raw numbers (proves the saved slippage)."""
    qty = sum(f["contracts"] for f in ex["fills"])
    vwap = sum(f["price"] * f["contracts"] for f in ex["fills"]) / qty
    btc = qty * ex["contract_value_btc"]
    return {"avg_fill_price": vwap, "btc": btc,
            "slippage_cost_usd": slippage_cost(ex["side"], ex["signal_price"], vwap, btc)}


def formula(side, signal, fill, btc):
    cost = slippage_cost(side, signal, fill, btc)
    if side == "buy":
        return f"(fill {fill:,.2f} − signal {signal:,.2f}) × {btc:.4f} BTC = {cost:+,.4f} USD"
    return f"(signal {signal:,.2f} − fill {fill:,.2f}) × {btc:.4f} BTC = {cost:+,.4f} USD"
