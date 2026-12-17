"""SIMULATED Demo-account data, only used when the user ticks 'Show simulated example' (no credentials).
Every object built here is labelled SIMULATED in the UI. Nothing here is sent anywhere."""
import numpy as np
import pandas as pd

SIM_TAG = "SIMULATED"


def simulated_fills(n_trades=36, seed=7, start_price=46000.0, now=None):
    """Round trips of 10-30 contracts, some entries split into partial fills; edge fades in the last 10."""
    rng = np.random.default_rng(seed)
    now = pd.Timestamp(now or pd.Timestamp.now(tz="UTC")).floor("min")
    t = now - pd.Timedelta(hours=2 * n_trades + 2)
    px, rows, fid = start_price, [], 1
    for i in range(n_trades):
        side = "buy" if rng.random() < 0.5 else "sell"
        size = int(rng.integers(10, 31))
        oid_in, oid_out = 900000 + 2 * i, 900001 + 2 * i
        parts = [size] if rng.random() < 0.5 else [size // 2, size - size // 2]
        for p in parts:
            rows.append(dict(id=fid, order_id=oid_in, product_symbol="BTCUSD", side=side, size=p,
                             price=round(px + rng.normal(0, 3), 1), created_at=t.isoformat(),
                             commission=round(p * 0.001 * px * 0.0005, 4), role="taker"))
            fid += 1
        p_win = 0.62 if i < n_trades - 10 else 0.35
        move = abs(rng.normal(120, 60)) * (1 if rng.random() < p_win else -1)
        exit_px = px + move if side == "buy" else px - move
        t += pd.Timedelta(minutes=int(rng.integers(20, 100)))
        rows.append(dict(id=fid, order_id=oid_out, product_symbol="BTCUSD", side="sell" if side == "buy" else "buy",
                         size=size, price=round(exit_px, 1), created_at=t.isoformat(),
                         commission=round(size * 0.001 * exit_px * 0.0005, 4), role="taker"))
        fid += 1
        px = exit_px
        t += pd.Timedelta(minutes=int(rng.integers(5, 30)))
    return rows


def simulated_positions(price=46000.0):
    return [{"product_symbol": "BTCUSD", "size": 25, "entry_price": str(price - 150), "mark_price": str(price),
             "unrealized_pnl": str(round(25 * 0.001 * 150, 4)), "realized_pnl": "0", "margin": "57.3"}]


def simulated_signals(fills_raw, last_n_trades=8, strategy="breakout-sim", seed=11):
    """SIMULATED signals for the last `last_n_trades` round trips (entry and exit), so the Fill Check,
    Loss Explainer and strategy-level views have something to show offline."""
    rng = np.random.default_rng(seed)
    df = pd.DataFrame(fills_raw)
    orders = df.groupby("order_id").agg(side=("side", "first"), t=("created_at", "min"),
                                         px=("price", lambda s: float(pd.to_numeric(s).mean()))).reset_index()
    orders = orders.sort_values("t").tail(2 * last_n_trades)
    rows = []
    for i, o in enumerate(orders.itertuples()):
        slip = abs(rng.normal(4, 3))
        intended = o.px - slip if o.side == "buy" else o.px + slip      # fills slightly worse than intended
        rows.append({"id": -(i + 1), "created_utc": pd.Timestamp(o.t) - pd.Timedelta(seconds=30), "symbol": "BTCUSD",
                     "side": o.side, "intended_price": round(intended, 1), "strategy": strategy,
                     "note": SIM_TAG, "order_id": str(o.order_id), "linked_utc": None})
    out = pd.DataFrame(rows)
    out["created_utc"] = pd.to_datetime(out["created_utc"], utc=True)
    return out
