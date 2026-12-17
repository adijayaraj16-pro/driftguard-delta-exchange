import json

import numpy as np
import pandas as pd
import pytest

from dg import allocation, audit, explain, fillcheck, regime, sample_data, trades
from dg.fillcheck import fills_frame

CV = 0.001


# ---------------------------------------------------------------- paper allocation
def test_deterioration_replay_cuts_then_restores_in_stages():
    steps, ch = allocation.run(allocation.scenario("deterioration"))
    path = [(c["from"], c["to"]) for c in ch]
    assert path == [(1.0, 0.7), (0.7, 0.4), (0.4, 0.7), (0.7, 1.0)]
    assert all(c["reason"] for c in ch)
    assert ch[0]["to_restore"] and ch[-1]["to_restore"] is None
    s = allocation.summary(steps)
    assert s["paper_throttled"]["max_drawdown"] < s["paper_full"]["max_drawdown"]


def test_short_streak_does_not_cut():
    steps, ch = allocation.run(allocation.scenario("short_streak"))
    assert ch == [] and (steps["alloc_next"] == 1.0).all()


def test_confirmation_rule_counts_consecutive_bad_trades():
    p = allocation.AllocParams(baseline_n=10, recent_n=5, short_n=3, confirm=3, recover_confirm=3)
    base = [1, 1, -1, 1, 1, -1, 1, 1, -1, 1]                       # 70%
    two_bad = base + [1, 1, 1, -1, -1, -1, 1, 1, 1, 1]
    assert allocation.run(two_bad, p)[1] == []
    long_bad = base + [1, 1, -1, -1, -1, -1, -1, -1, -1]
    assert allocation.run(long_bad, p)[1][0]["to"] == 0.7


def test_allocation_applies_to_next_trade_and_twin_is_full_size():
    steps, ch = allocation.run(allocation.scenario("deterioration"))
    k = ch[0]["trade"]                     # cut decided after trade k
    assert steps.loc[k - 1, "alloc_applied"] == 1.0 and steps.loc[k, "alloc_applied"] == 0.7
    assert (steps["paper_full"] == steps["net_pnl"]).all()
    assert np.allclose(steps["paper_throttled"], steps["alloc_applied"] * steps["net_pnl"])


def test_allocation_insufficient_history():
    steps, ch = allocation.run([1, -1, 1])
    assert steps.empty and "Insufficient history" in ch[0]["reason"]


def test_audit_trail_dedupes(tmp_path):
    p = str(tmp_path / "a.jsonl")
    ch = allocation.run(allocation.scenario("deterioration"))[1]
    assert audit.append_changes(p, "replay", "simulated", ch) == 4
    assert audit.append_changes(p, "replay", "simulated", ch) == 0
    rows = audit.read(p)
    assert len(rows) == 4 and rows[0]["data_origin"] == "simulated" and "reason" in rows[0]


# ---------------------------------------------------------------- regime
def _hourly(vols, seed=0):
    # alternating +/- returns: exact, noise-free volatility per block
    r = np.concatenate([v / np.sqrt(24 * 365) * np.where(np.arange(n) % 2, 1.0, -1.0) for v, n in vols])
    t = pd.date_range("2026-11-01", periods=len(r), freq="h", tz="UTC")
    return pd.DataFrame({"time": t, "close": 46000 * np.exp(np.cumsum(r))})


def test_regime_calm_then_stress():
    lab = regime.label(_hourly([(0.4, 24 * 20), (1.6, 48)]))
    assert lab["regime"].iloc[24 * 18] == "CALM"
    assert lab["regime"].iloc[-1] == "STRESS"
    assert lab["regime"].iloc[: 24 * 7].isna().all()          # needs 7 days of history: causal, no look-ahead


def test_results_by_regime_and_insufficient():
    lab = regime.label(_hourly([(0.4, 24 * 20), (1.6, 48)]))
    t = pd.DataFrame({"open_utc": [lab["time"].iloc[24 * 18 + i] for i in range(6)] + [lab["time"].iloc[-2]],
                      "net_pnl": [5, -2, 3, 4, -1, 2, -10]})
    tbl, unknown = regime.results_by_regime(t, regime.regime_at(lab, t["open_utc"]))
    tbl = tbl.set_index("regime")
    assert tbl.loc["CALM", "trades"] == 6 and tbl.loc["CALM", "verdict"] == "averaged a profit"
    assert tbl.loc["STRESS", "trades"] == 1 and tbl.loc["STRESS", "verdict"] == "Insufficient history"
    assert unknown == 0


def test_hmm_latest_renames_trending(tmp_path):
    (tmp_path / "out").mkdir()
    pd.DataFrame({"date": ["2026-12-11"], "regime": ["TRENDING"], "p_calm": [0.1], "p_trending": [0.8],
                  "p_stress": [0.1]}).to_csv(tmp_path / "out" / "regimes.csv", index=False)
    h = regime.hmm_latest(str(tmp_path))
    v = list(h.values())[0]
    assert v["regime"] == "ELEVATED" and "ELEVATED" in v["probs"]


# ---------------------------------------------------------------- loss explainer
def _f(id_, oid, side, size, price, t, fee):
    return {"id": id_, "order_id": oid, "product_symbol": "BTCUSD", "side": side, "size": size, "price": str(price),
            "created_at": t, "commission": str(fee), "role": "taker"}


def _sig(oid, side, price):
    return {"id": 1, "created_utc": pd.Timestamp("2026-12-11", tz="UTC"), "symbol": "BTCUSD", "side": side,
            "intended_price": price, "strategy": "A", "note": "", "order_id": oid, "linked_utc": None}


@pytest.mark.parametrize("side,entry_px,exit_px", [("buy", [46010, 46020], 46100), ("sell", [46000, 45990], 45900)])
def test_explainer_components_sum_to_net(side, entry_px, exit_px):
    ex_side = "sell" if side == "buy" else "buy"
    raw = [_f(1, 10, side, 40, entry_px[0], "2026-12-11T09:00:00Z", 0.9),
           _f(2, 10, side, 60, entry_px[1], "2026-12-11T09:00:01Z", 1.4),
           _f(3, 20, ex_side, 100, exit_px, "2026-12-11T10:00:00Z", 2.3)]
    fl = fills_frame(raw)
    sig = pd.DataFrame([_sig("10", side, 46000.0 if side == "buy" else 46005.0), _sig("20", ex_side, 46110.0 if side == "buy" else 45895.0)])
    tr = trades.closed_trades(fl, CV, {}).iloc[0]
    out, err = explain.explain(tr, fl, sig, CV, funding=-0.5)
    assert err is None
    assert out["sum"] == pytest.approx(out["net_pnl"], abs=1e-9) and abs(out["residual"]) < 1e-9
    t = out["table"].set_index("component")["usd"]
    vwap = (40 * entry_px[0] + 60 * entry_px[1]) / 100
    if side == "buy":
        assert t["Entry slippage"] == pytest.approx(-(vwap - 46000) * 0.1)
        assert t["Price move at intended prices"] == pytest.approx((46110 - 46000) * 0.1)
    else:
        assert t["Entry slippage"] == pytest.approx(-(46005 - vwap) * 0.1)
    assert t["Fees"] == pytest.approx(-4.6) and t["Funding"] == pytest.approx(-0.5)


def test_explainer_flags_missing_exit_signal_and_funding():
    raw = [_f(1, 10, "buy", 100, 46010, "2026-12-11T09:00:00Z", 1), _f(2, 20, "sell", 100, 46100, "2026-12-11T10:00:00Z", 1)]
    fl = fills_frame(raw)
    tr = trades.closed_trades(fl, CV, {}).iloc[0]
    out, err = explain.explain(tr, fl, pd.DataFrame([_sig("10", "buy", 46000.0)]), CV)
    assert any("exit signal" in f for f in out["flags"]) and any("funding" in f for f in out["flags"])
    assert abs(out["residual"]) < 1e-9


def test_explainer_rejects_flip():
    raw = [_f(1, 10, "buy", 100, 46000, "2026-12-11T09:00:00Z", 1), _f(2, 20, "sell", 150, 46100, "2026-12-11T10:00:00Z", 1)]
    fl = fills_frame(raw)
    tr = trades.closed_trades(fl, CV, {}).iloc[0]
    out, err = explain.explain(tr, fl, pd.DataFrame(), CV)
    assert out is None and err


def test_funding_parser():
    tx = [{"transaction_type": "funding", "amount": "-0.12", "created_at": "2026-12-11T09:30:00Z", "product": {"symbol": "BTCUSD"}},
          {"transaction_type": "funding", "amount": "-0.10", "created_at": "2026-12-12T09:30:00Z", "product": {"symbol": "BTCUSD"}},
          {"transaction_type": "deposit", "amount": "100", "created_at": "2026-12-11T09:40:00Z"}]
    s, e = pd.Timestamp("2026-12-11T09:00Z"), pd.Timestamp("2026-12-11T10:00Z")
    assert explain.funding_for(tx, "BTCUSD", s, e) == pytest.approx(-0.12)
    assert explain.funding_for(None, "BTCUSD", s, e) is None
    assert explain.funding_for([{"transaction_type": "funding"}], "BTCUSD", s, e) is None


# ---------------------------------------------------------------- sanitized example
def test_sanitized_example_has_no_ids_and_replays(tmp_path):
    raw = [_f(111, 999, "buy", 30, 46010, "2026-12-11T09:00:01Z", 1), _f(112, 999, "buy", 70, 46020, "2026-12-11T09:00:02Z", 1)]
    fl = fills_frame(raw)
    sig = pd.DataFrame([_sig("999", "buy", 46000.0)])
    row = fillcheck.fill_check(fl, sig, CV).iloc[0]
    ex = fillcheck.sanitized_example(row, fl, CV)
    txt = json.dumps(ex)
    assert "999" not in txt and "111" not in txt and "order_id" not in txt and "id" not in ex
    rc = fillcheck.replay_example(json.loads(txt))
    assert rc["slippage_cost_usd"] == pytest.approx(ex["slippage_cost_usd"]) == pytest.approx((46017 - 46000) * 0.1)
    assert "(fill" in fillcheck.formula("buy", 46000, 46017, 0.1)


def test_simulated_signals_link_entry_and_exit():
    raw = sample_data.simulated_fills()
    s = sample_data.simulated_signals(raw, last_n_trades=4)
    assert len(s) == 8 and (s["note"] == "SIMULATED").all()
    fc = fillcheck.fill_check(fills_frame(raw), s, CV)
    m = fc[fc["status"] == "matched"]
    assert len(m) == 8 and (m["slippage_cost"] > 0).all()        # simulated fills are a bit worse than intended


def test_regime_at_mixed_time_units():
    lab = regime.label(_hourly([(0.4, 24 * 20)]))
    lab["time"] = lab["time"].astype("datetime64[s, UTC]")
    t = pd.Series(pd.to_datetime([lab["time"].iloc[-1]], utc=True).astype("datetime64[us, UTC]"))
    assert regime.regime_at(lab, t).iloc[0] == "CALM"
