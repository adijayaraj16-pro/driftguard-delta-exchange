import json

import pytest

from dg import drift, market
from dg.delta_client import DeltaError
from tests.fakes import NOT_FOUND, TIMEOUT, FakeClient, candle_rows


def pnl(wins, losses):
    return [10.0] * wins + [-5.0] * losses


def test_watch_at_exactly_20pct_relative_drop():
    # baseline 20 trades at 60% (12 wins), recent 25 trades at 48% (12 wins) -> 48% <= 0.6*0.8 -> WATCH
    r = drift.evaluate(pnl(12, 8) + pnl(12, 13), recent_n=25, baseline_n=20)
    assert r.baseline_win_rate == pytest.approx(0.60) and r.recent_win_rate == pytest.approx(0.48)
    assert r.threshold == pytest.approx(0.48) and r.status == "WATCH"


def test_no_watch_just_above_threshold():
    r = drift.evaluate(pnl(12, 8) + pnl(5, 5), recent_n=10, baseline_n=20)   # 50% > 48%
    assert r.status == "OK"


def test_baseline_is_separate_earlier_window():
    old_noise = pnl(0, 30)                       # ignored: older than baseline
    r = drift.evaluate(old_noise + pnl(6, 4) + pnl(4, 6), recent_n=10, baseline_n=10)
    assert r.baseline_win_rate == pytest.approx(0.6) and r.recent_win_rate == pytest.approx(0.4)
    assert r.status == "WATCH"


def test_insufficient_history():
    r = drift.evaluate(pnl(5, 5), recent_n=10, baseline_n=20)
    assert r.status == "INSUFFICIENT" and "Insufficient history" in r.message


def test_payoff_ratio():
    assert drift.payoff_ratio([10, 20, -5, -10]) == pytest.approx(15 / 7.5)
    assert drift.payoff_ratio([1, 2]) is None


def test_fallback_testnet_ok_writes_cache(tmp_path):
    cache = tmp_path / "c.json"
    md = market.fetch_candles(str(cache), clients=[("testnet", FakeClient("https://t", candle_rows())),
                                                   ("public", FakeClient("https://p", error=TIMEOUT))])
    assert md.origin == "testnet" and "REAL" in md.label and len(md.df) == 5
    assert json.loads(cache.read_text())["origin"] == "testnet"


def test_fallback_to_public_on_404_or_empty(tmp_path):
    for testnet in (FakeClient("https://t", error=NOT_FOUND), FakeClient("https://t", rows=[])):
        md = market.fetch_candles(str(tmp_path / "c.json"),
                                  clients=[("testnet", testnet), ("public", FakeClient("https://p", candle_rows(7)))])
        assert md.origin == "public" and len(md.df) == 7 and md.errors


def test_fallback_to_cache_then_synthetic(tmp_path):
    cache = str(tmp_path / "c.json")
    market.fetch_candles(cache, clients=[("public", FakeClient("https://p", candle_rows(4)))])
    down = [("testnet", FakeClient("https://t", error=TIMEOUT)), ("public", FakeClient("https://p", error=TIMEOUT))]
    md = market.fetch_candles(cache, clients=down)
    assert md.origin == "cached" and "CACHED" in md.label and len(md.df) == 4
    md2 = market.fetch_candles(str(tmp_path / "none.json"), clients=down)
    assert md2.origin == "synthetic" and "SYNTHETIC" in md2.label and len(md2.df) > 0


def test_invalid_candle_payload_falls_through(tmp_path):
    bad = FakeClient("https://t", rows=[{"foo": 1}])
    md = market.fetch_candles(str(tmp_path / "c.json"), clients=[("testnet", bad)])
    assert md.origin == "synthetic"


def test_contract_value_verified_then_cached(tmp_path):
    cache = str(tmp_path / "p.json")
    cv, note = market.contract_value(cache, client=FakeClient("https://t"))
    assert cv == 0.001 and "verified" in note
    cv2, note2 = market.contract_value(cache, client=FakeClient("https://t", error=TIMEOUT))
    assert cv2 == 0.001 and "cached" in note2
    cv3, note3 = market.contract_value(str(tmp_path / "x.json"), client=FakeClient("https://t", error=TIMEOUT))
    assert cv3 is None and "could not be verified" in note3


def test_simulated_fills_are_tagged_and_produce_drift():
    from dg import fillcheck, sample_data, trades
    ct = trades.closed_trades(fillcheck.fills_frame(sample_data.simulated_fills()), 0.001)
    assert len(ct) == 36
    assert drift.evaluate(ct["net_pnl"]).status in {"OK", "WATCH"}
    assert sample_data.SIM_TAG == "SIMULATED"
