"""SQLite signal log: the intended trade, recorded BEFORE the Demo order is placed."""
import sqlite3
from datetime import datetime, timezone

import pandas as pd

ALLOWED_SYMBOLS = {"BTCUSD"}


def connect(path):
    con = sqlite3.connect(path, check_same_thread=False)
    con.execute("""CREATE TABLE IF NOT EXISTS signals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_utc TEXT NOT NULL,
        symbol TEXT NOT NULL,
        side TEXT NOT NULL CHECK (side IN ('buy','sell')),
        intended_price REAL NOT NULL CHECK (intended_price > 0),
        strategy TEXT NOT NULL,
        note TEXT,
        order_id TEXT UNIQUE,
        linked_utc TEXT)""")
    con.commit()
    return con


def add_signal(con, symbol, side, price, strategy, note="", now=None):
    symbol, side, strategy = symbol.strip().upper(), side.strip().lower(), strategy.strip()
    if symbol not in ALLOWED_SYMBOLS:
        raise ValueError(f"symbol must be one of {sorted(ALLOWED_SYMBOLS)}")
    if side not in ("buy", "sell"):
        raise ValueError("side must be Buy or Sell")
    if not price or float(price) <= 0:
        raise ValueError("intended price must be positive")
    if not strategy:
        raise ValueError("strategy name is required")
    ts = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    cur = con.execute("INSERT INTO signals (created_utc, symbol, side, intended_price, strategy, note) VALUES (?,?,?,?,?,?)",
                      (ts, symbol, side, float(price), strategy, note))
    con.commit()
    return cur.lastrowid


def signals(con):
    df = pd.read_sql_query("SELECT * FROM signals ORDER BY id DESC", con)
    df["created_utc"] = pd.to_datetime(df["created_utc"], utc=True)
    return df


def link_order(con, signal_id, order_id, order_fills: pd.DataFrame, max_delay_min=120):
    """Validate symbol, side and timing against the order's fills, then store the link."""
    order_id = str(order_id).strip()
    row = con.execute("SELECT created_utc, symbol, side FROM signals WHERE id=?", (signal_id,)).fetchone()
    if row is None:
        raise ValueError("signal not found")
    other = con.execute("SELECT id FROM signals WHERE order_id=? AND id<>?", (order_id, signal_id)).fetchone()
    if other:
        raise ValueError(f"order {order_id} is already linked to signal #{other[0]}")
    f = order_fills[order_fills["order_id"].astype(str) == order_id] if len(order_fills) else order_fills
    if f is None or len(f) == 0:
        raise ValueError(f"no fills found for order {order_id}")
    created = pd.Timestamp(row[0])
    syms, sides = set(f["product_symbol"]), set(f["side"].str.lower())
    if syms != {row[1]}:
        raise ValueError(f"symbol mismatch: signal {row[1]}, order {', '.join(sorted(syms))}")
    if sides != {row[2]}:
        raise ValueError(f"side mismatch: signal {row[2]}, order {', '.join(sorted(sides))}")
    first = f["created_at"].min()
    if first < created:
        raise ValueError(f"order filled at {first:%H:%M:%S} UTC, before the signal ({created:%H:%M:%S} UTC)")
    if first > created + pd.Timedelta(minutes=max_delay_min):
        raise ValueError(f"order filled more than {max_delay_min} min after the signal")
    con.execute("UPDATE signals SET order_id=?, linked_utc=? WHERE id=?",
                (order_id, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), signal_id))
    con.commit()
