from datetime import datetime, timezone

import pandas as pd
import pytest

from dg import fillcheck, store, trades
from dg.fillcheck import NO_SIGNAL, fills_frame, order_summary, slippage_cost

CV = 0.001  # BTC per BTCUSD contract on Delta India


def f(id_, oid, side, size, price, t, fee=0.0, sym="BTCUSD"):
    return {"id": id_, "order_id": oid, "product_symbol": sym, "side": side, "size": size, "price": str(price),
            "created_at": t, "commission": str(fee), "role": "taker"}


PARTIALS = [f(1, 111, "buy", 10, 46000.0, "2026-12-11T09:00:01Z"),
            f(2, 111, "buy", 30, 46010.0, "2026-12-11T09:00:02Z"),
            f(2, 111, "buy", 30, 46010.0, "2026-12-11T09:00:02Z"),   # duplicate of fill 2 (e.g. pagination overlap)
            f(3, 111, "buy", 60, 46020.0, "2026-12-11T09:00:03Z")]


def test_partial_fills_dedup_and_vwap():
    df = fills_frame(PARTIALS)
    assert len(df) == 3
    o = order_summary(df, CV).iloc[0]
    assert o["contracts"] == 100 and o["fills"] == 3
    assert o["avg_fill_price"] == pytest.approx((10 * 46000 + 30 * 46010 + 60 * 46020) / 100)
    assert o["btc"] == pytest.approx(0.1)


def test_unverified_multiplier_blocks_conversion():
    with pytest.raises(ValueError):
        order_summary(fills_frame(PARTIALS), None)
    with pytest.raises(ValueError):
        order_summary(fills_frame(PARTIALS), 0)


def test_slippage_buy_and_sell_signs():
    assert slippage_cost("buy", 46000, 46010, 0.1) == pytest.approx(1.0)     # paid 10 more per BTC -> cost
    assert slippage_cost("buy", 46000, 45990, 0.1) == pytest.approx(-1.0)    # bought cheaper -> saving
    assert slippage_cost("sell", 46000, 45990, 0.1) == pytest.approx(1.0)    # sold lower -> cost
    assert slippage_cost("sell", 46000, 46010, 0.1) == pytest.approx(-1.0)   # sold higher -> saving
    with pytest.raises(ValueError):
        slippage_cost("hold", 1, 1, 1)


def _db_with_signal(tmp_path, side="buy", price=46000.0, when="2026-12-11T08:59:00"):
    con = store.connect(str(tmp_path / "s.db"))
    sid = store.add_signal(con, "BTCUSD", side.capitalize(), price, "breakout",
                           now=datetime.fromisoformat(when).replace(tzinfo=timezone.utc))
    return con, sid


def test_fill_check_matched_and_unmatched(tmp_path):
    con, sid = _db_with_signal(tmp_path)
    raw = PARTIALS + [f(9, 222, "sell", 5, 46100.0, "2026-12-11T09:30:00Z")]
    df = fills_frame(raw)
    store.link_order(con, sid, "111", df)
    fc = fillcheck.fill_check(df, store.signals(con), CV).set_index("order_id")
    vwap = (10 * 46000 + 30 * 46010 + 60 * 46020) / 100
    assert fc.loc["111", "status"] == "matched"
    assert fc.loc["111", "slippage_cost"] == pytest.approx((vwap - 46000) * 0.1)
    assert fc.loc["222", "status"] == NO_SIGNAL and pd.isna(fc.loc["222", "slippage_cost"])


@pytest.mark.parametrize("signal_side,when,err", [
    ("sell", "2026-12-11T08:59:00", "side mismatch"),
    ("buy", "2026-12-11T09:10:00", "before the signal"),
    ("buy", "2026-12-11T05:00:00", "after the signal"),
])
def test_link_validation(tmp_path, signal_side, when, err):
    con, sid = _db_with_signal(tmp_path, signal_side, when=when)
    with pytest.raises(ValueError, match=err):
        store.link_order(con, sid, "111", fills_frame(PARTIALS), max_delay_min=120)


def test_link_rejects_wrong_symbol_and_unknown_order(tmp_path):
    con, sid = _db_with_signal(tmp_path)
    eth = fills_frame([f(1, 333, "buy", 1, 3000, "2026-12-11T09:00:00Z", sym="ETHUSD")])
    with pytest.raises(ValueError, match="symbol mismatch"):
        store.link_order(con, sid, "333", eth)
    with pytest.raises(ValueError, match="no fills"):
        store.link_order(con, sid, "999", eth)


def test_signal_validation(tmp_path):
    con = store.connect(str(tmp_path / "s.db"))
    for args in [("ETHUSD", "buy", 1, "x"), ("BTCUSD", "hold", 1, "x"), ("BTCUSD", "buy", 0, "x"), ("BTCUSD", "buy", 1, " ")]:
        with pytest.raises(ValueError):
            store.add_signal(con, *args)


def test_round_trips_net_pnl_and_strategy():
    raw = [f(1, 1, "buy", 50, 46000, "2026-12-11T09:00:00Z", fee=1.0),
           f(2, 1, "buy", 50, 46100, "2026-12-11T09:00:01Z", fee=1.0),
           f(3, 2, "sell", 100, 46200, "2026-12-11T09:10:00Z", fee=2.0),      # close: +0.1 BTC * (46200-46050)
           f(4, 3, "sell", 20, 46200, "2026-12-11T09:20:00Z", fee=0.5),
           f(5, 4, "buy", 40, 46300, "2026-12-11T09:30:00Z", fee=1.0)]        # closes short (-2) and opens long 20
    ct = trades.closed_trades(fills_frame(raw), CV, {"1": "A", "2": "A"})
    assert len(ct) == 2
    assert ct.iloc[0]["gross_pnl"] == pytest.approx(0.1 * 150)
    assert ct.iloc[0]["net_pnl"] == pytest.approx(15 - 4)
    assert ct.iloc[0]["strategy"] == "A"
    assert ct.iloc[1]["gross_pnl"] == pytest.approx(-0.02 * 100)
    assert ct.iloc[1]["fees"] == pytest.approx(0.5 + 0.5)               # half of the flipping fill's fee
    assert pd.isna(ct.iloc[1]["strategy"])                                # orders not linked -> account-level
