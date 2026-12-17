"""Rebuild closed round-trip trades from fills (average-cost method) for one symbol."""
import pandas as pd


def closed_trades(fills: pd.DataFrame, contract_value, order_strategy=None, symbol="BTCUSD"):
    """A trade opens when the position leaves 0 and closes when it returns to 0 (a flip closes one and opens
    the next). net_pnl = realised PnL - commissions of the fills in that trade, in USD.
    strategy = the single strategy all of the trade's orders were linked to, else None."""
    order_strategy = order_strategy or {}
    f = fills[fills["product_symbol"] == symbol].sort_values("created_at")
    trades, pos, avg = [], 0.0, 0.0
    cur = None
    for _, x in f.iterrows():
        q = x["size"] * contract_value * (1 if x["side"] == "buy" else -1)
        fee, px = x["commission"], x["price"]
        while abs(q) > 1e-12:
            if cur is None:
                cur = {"open_utc": x["created_at"], "gross_pnl": 0.0, "fees": 0.0, "orders": set(), "max_btc": 0.0}
            share = 1.0
            if pos == 0 or (pos > 0) == (q > 0):                       # open / add
                avg = (avg * abs(pos) + px * abs(q)) / (abs(pos) + abs(q))
                pos += q
                step = q
            else:                                                     # reduce / close / flip
                step = -pos if abs(q) >= abs(pos) else q
                cur["gross_pnl"] += (px - avg) * abs(step) * (1 if pos > 0 else -1)
                pos += step
                share = abs(step) / abs(q)
            cur["fees"] += fee * share
            fee -= fee * share
            cur["orders"].add(str(x["order_id"]))
            cur["max_btc"] = max(cur["max_btc"], abs(pos))
            q -= step
            if abs(pos) < 1e-12:
                pos, avg = 0.0, 0.0
                strats = {order_strategy.get(o) for o in cur["orders"]}
                trades.append({"open_utc": cur["open_utc"], "close_utc": x["created_at"],
                               "size_btc": cur["max_btc"], "gross_pnl": cur["gross_pnl"], "fees": cur["fees"],
                               "net_pnl": cur["gross_pnl"] - cur["fees"], "orders": ",".join(sorted(cur["orders"])),
                               "strategy": strats.pop() if len(strats) == 1 and None not in strats else None})
                cur = None
    return pd.DataFrame(trades, columns=["open_utc", "close_utc", "size_btc", "gross_pnl", "fees", "net_pnl",
                                         "orders", "strategy"])
