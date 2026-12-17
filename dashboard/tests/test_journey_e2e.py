"""End to end on the live journey (no simulated data): Passport -> paper trades on real prices -> drift watch ->
in-trade guard -> pre-trade gate -> journey log has every stage."""
import sys
from pathlib import Path

APP = str(Path(__file__).resolve().parents[1] / "app.py")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def test_journey_log_pre_trade_order_in_trade(monkeypatch, tmp_path):
    from streamlit.testing.v1 import AppTest
    import flow_ui
    from dg import journal, order_send
    monkeypatch.setenv("DG_OFFLINE", "1")                       # cached REAL Delta prices, no network in the test
    monkeypatch.setattr(flow_ui, "JPATH", str(tmp_path / "journal.jsonl"))
    at = AppTest.from_file(APP, default_timeout=600)
    at.session_state["flow_step"] = 3
    at.run()
    [b for b in at.button if (b.key or "") == "flow_mkpp"][0].click().run()
    at.session_state["flow_step"] = 6
    at.run()
    d = at.session_state["flow_drift"]
    assert d is not None and d["badge"] == "PAPER" and len(d["trades"]) >= 20     # real-price paper trades, not SIMULATED
    at.session_state["flow_step"] = 8
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    big = [n for n in at.number_input if (n.key or "").startswith("guard_n_")][0]
    big.set_value(50000).run()
    assert at.session_state["guard_last"]["action"] == "RESIZE"
    assert at.session_state["guard_last"]["gate"] in ("BLOCK", "RESIZE")
    ev = journal.read(flow_ui.JPATH)
    stages = {e["stage"] for e in ev}
    assert {"SETUP", "DRIFT", "IN-TRADE", "PRE-TRADE"} <= stages, stages
    for e in ev:
        assert all(e[k] for k in journal.FIELDS), e                 # every event answers all five questions
    gi = [e for e in ev if e["stage"] == "IN-TRADE"][-1]
    assert gi["decision"].startswith("RESIZE") and "keep" in gi["decision"]


def test_journal_order_event_shape(tmp_path):
    from dg import journal
    p = str(tmp_path / "j.jsonl")
    journal.add(p, "ORDER", "Clicked Send", "sell 3 BTCUSD (reduce-only)", "SENT", "resize", "Delta Demo order 7", now=0)
    e = journal.read(p)[-1]
    assert e["stage"] == "ORDER" and e["time"].startswith("1970-01-01") and e["action"] == "Delta Demo order 7"


def test_send_click_is_logged_as_order(monkeypatch, tmp_path):
    """Trader clicks Send on the gate ticket: the (faked) Delta Demo reply lands in the journey log as ORDER."""
    from streamlit.testing.v1 import AppTest
    import flow_ui
    from dg import journal, order_send
    monkeypatch.setenv("DG_OFFLINE", "1")
    monkeypatch.setattr(flow_ui, "JPATH", str(tmp_path / "journal.jsonl"))
    monkeypatch.setattr(flow_ui, "_demo_creds", lambda: ("k", "s"))
    sent = []
    monkeypatch.setattr(order_send, "send_to_demo",
                        lambda t, k, s, confirmed=False, **kw: sent.append((t, confirmed)) or
                        {"ok": True, "status": 200, "id": 99, "state": "closed", "size": t["body"]["size"], "side": t["body"]["side"]})
    real_off = flow_ui._off
    at = AppTest.from_file(APP, default_timeout=600)
    at.session_state["flow_step"] = 3
    at.run()
    [b for b in at.button if (b.key or "") == "flow_mkpp"][0].click().run()
    at.session_state["flow_step"] = 6
    at.run()
    at.session_state["flow_step"] = 8
    at.session_state["guard_state"] = "HEALTHY"
    at.run()
    [n for n in at.number_input if (n.key or "").startswith("guard_n_")][0].set_value(1).run()
    at.number_input(key="gate_n").set_value(1).run()
    monkeypatch.setattr(flow_ui, "_off", lambda: False)               # enable the button; data stays cached (env offline)
    at.run()
    btn = [b for b in at.button if (b.key or "").startswith("send_orderasdriftguard")]
    assert btn and not btn[0].disabled, [(b.key, b.disabled) for b in at.button if (b.key or "").startswith("send_")]
    btn[0].click().run()
    monkeypatch.setattr(flow_ui, "_off", real_off)
    assert sent and sent[-1][1] is True                               # only the click sends, with confirmed=True
    o = [e for e in journal.read(flow_ui.JPATH) if e["stage"] == "ORDER"][-1]
    assert o["decision"] == "SENT" and "99" in o["action"] and "buy 1 BTCUSD" in o["detected"]


def test_fmt_missing_values_show_a_dash():
    from dg.labels import fmt
    assert fmt(None, ".0%") == "—" and fmt(float("nan"), ",.2f") == "—" and fmt("x", ".1f") == "—"
    assert fmt(0.5, ".0%") == "50%" and fmt(1234.5, ",.1f") == "1,234.5"


def test_passport_with_zero_trades_does_not_crash(monkeypatch, tmp_path):
    """Step 3 on a strategy that never trades: win rate etc. are None, the page shows dashes, no exception."""
    from streamlit.testing.v1 import AppTest
    import flow_ui
    from dg import passport
    monkeypatch.setenv("DG_OFFLINE", "1")
    monkeypatch.setattr(flow_ui, "JPATH", str(tmp_path / "journal.jsonl"))
    real = passport.build
    def no_trades(*a, **k):
        pp, extra = real(*a, **k)
        pp["baseline"].update(trades=0, trades_per_day=0.0, win_rate=None, avg_win=None, avg_loss=None,
                              expectancy=None, fee_share=None)
        return pp, extra
    monkeypatch.setattr(passport, "build", no_trades)
    at = AppTest.from_file(APP, default_timeout=600)
    at.session_state["flow_step"] = 3
    at.run()
    [b for b in at.button if (b.key or "") == "flow_mkpp"][0].click().run()
    assert not at.exception, [e.value for e in at.exception]
    for step in (4, 5, 6, 7, 8):
        at.session_state["flow_step"] = step
        at.run()
        assert not at.exception, (step, [e.value for e in at.exception])


def test_fast_timeframe_still_gets_20_real_paper_trades(monkeypatch, tmp_path):
    """5m loads only 7 days for the chart; the automatic paper run must reach the 20 trades drift watch needs by
    using a longer window of REAL Delta 5m candles (never simulated data)."""
    from streamlit.testing.v1 import AppTest
    import flow_ui
    monkeypatch.setenv("DG_OFFLINE", "1")
    monkeypatch.setattr(flow_ui, "JPATH", str(tmp_path / "journal.jsonl"))
    at = AppTest.from_file(APP, default_timeout=600)
    at.session_state["flow_step"] = 1
    at.run()
    at.selectbox(key="dial_tf").set_value("5m").run()
    at.session_state["flow_step"] = 3
    at.run()
    [b for b in at.button if (b.key or "") == "flow_mkpp"][0].click().run()
    at.session_state["flow_step"] = 6
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    d = at.session_state["flow_drift"]
    assert d is not None and d["badge"] == "PAPER" and len(d["trades"]) >= 20, len(at.session_state["flow_live_trades"])
    for step in (7, 8):
        at.session_state["flow_step"] = step
        at.run()
        assert not at.exception, (step, [e.value for e in at.exception])


def test_import_strategy_file_starts_at_step_2_and_runs_to_8(monkeypatch, tmp_path):
    """Import mode: load a strategy file (same as Export), journey continues at step 2 and reaches step 8."""
    import json
    from streamlit.testing.v1 import AppTest
    import flow_ui
    from dg import spec
    monkeypatch.setenv("DG_OFFLINE", "1")
    monkeypatch.setattr(flow_ui, "JPATH", str(tmp_path / "journal.jsonl"))
    sp = spec.preset("Short strangle (unhedged)")
    at = AppTest.from_file(APP, default_timeout=600)
    at.run()
    at.radio(key="flow_mode").set_value("import").run()
    assert at.session_state["flow_step"] == 1 and not at.exception
    nav2 = [b for b in at.button if (b.key or "") == "flow_nav_2"][0]
    assert nav2.disabled                                     # nothing loaded yet
    at.text_area(key="flow_paste").set_value(json.dumps({"driftguard_strategy": 1, **sp.to_dict()})).run()
    at.button(key="flow_do_import").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["flow_step"] == 2 and at.session_state["flow_imported"] == sp.name
    assert at.session_state["flow_spec"]["options"]["structure"] == "short_strangle"
    [b for b in at.button if (b.key or "") == "flow_nav_3"][0].click().run()
    [b for b in at.button if (b.key or "") == "flow_mkpp"][0].click().run()
    for step in (4, 6, 7, 8):
        at.session_state["flow_step"] = step
        at.run()
        assert not at.exception, (step, [e.value for e in at.exception])


def test_import_rejects_bad_files():
    import flow_ui
    assert flow_ui.parse_strategy("not json")[1]
    assert flow_ui.parse_strategy("[1,2]")[1]
    sp, errs = flow_ui.parse_strategy('{"strategy": {"name": "x", "leverage": 5, "timeframe": "1h"}}')
    assert not errs and sp.leverage == 5


def test_build_options_type_and_export(monkeypatch, tmp_path):
    from streamlit.testing.v1 import AppTest
    import flow_ui
    monkeypatch.setenv("DG_OFFLINE", "1")
    monkeypatch.setattr(flow_ui, "JPATH", str(tmp_path / "journal.jsonl"))
    at = AppTest.from_file(APP, default_timeout=600)
    at.run()
    assert at.session_state["flow_spec"]["options"]["structure"] == "none"      # futures by default
    at.radio(key="dial_type").set_value("options").run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["flow_spec"]["options"]["structure"] != "none"
    at.radio(key="dial_type").set_value("futures").run()
    assert at.session_state["flow_spec"]["options"]["structure"] == "none"


def test_step6_never_blocks_with_few_or_zero_trades(monkeypatch, tmp_path):
    """A strategy that barely trades (or sizes to 0 contracts) still opens steps 7 and 8, with NOT ENOUGH DATA."""
    from streamlit.testing.v1 import AppTest
    import flow_ui
    from dg import spec
    monkeypatch.setenv("DG_OFFLINE", "1")
    monkeypatch.setattr(flow_ui, "JPATH", str(tmp_path / "journal.jsonl"))
    for kw in ({"dial_acct": 1.0, "dial_size": 1.0, "dial_lev": 1.0},      # rounds to 0 contracts
               {"dial_fast": 300, "dial_slow": 800, "dial_tf": "4h"}):   # trades very rarely
        at = AppTest.from_file(APP, default_timeout=600)
        at.run()
        for k, v in kw.items():
            at.session_state[k] = v
        at.run()
        [b for b in at.button if (b.key or "") == "flow_nav_3"][0].click().run()
        [b for b in at.button if (b.key or "") == "flow_mkpp"][0].click().run()
        for step in (6, 7, 8):
            at.session_state["flow_step"] = step
            at.run()
            assert not at.exception, (kw, step, [e.value for e in at.exception])
        assert at.session_state["flow_drift"]["state"] == "NOT ENOUGH DATA", kw
        assert at.session_state["flow_paper_why"], kw
        print(kw, "->", at.session_state["flow_paper_why"])


def test_step8_hedge_first_with_comparison(monkeypatch, tmp_path):
    """Step 8 Position guard: hedge ticket first (keeps full position), resize second, ESTIMATE comparison table;
    with no hedge contract the resize is the recommendation."""
    from streamlit.testing.v1 import AppTest
    import flow_ui
    monkeypatch.setenv("DG_OFFLINE", "1")
    monkeypatch.setattr(flow_ui, "JPATH", str(tmp_path / "journal.jsonl"))
    at = AppTest.from_file(APP, default_timeout=600)
    at.session_state["flow_step"] = 3
    at.run()
    [b for b in at.button if (b.key or "") == "flow_mkpp"][0].click().run()
    at.session_state["flow_step"] = 6
    at.run()
    at.session_state["flow_step"] = 8
    at.run()
    [n for n in at.number_input if (n.key or "").startswith("guard_n_")][0].set_value(50000).run()
    assert not at.exception, [e.value for e in at.exception]
    labels = [m.value for m in at.markdown if m.value.startswith("**Recommended:") or m.value.startswith("**Fallback:")]
    tables = [d.value for d in at.dataframe if "Futures volume kept" in list(d.value.iloc[:, 0].astype(str))]
    if any("Recommended: hedge (keep full position)" in x for x in labels):
        assert labels[0].startswith("**Recommended: hedge") and any(x.startswith("**Fallback: resize") for x in labels[1:])
        t = tables[0]
        assert list(t.iloc[:, 0]) == ["Futures volume kept", "Extra options trade", "Cost to the trader", "Estimated Delta fee"]
        assert t.iloc[0]["Hedge"] == "100%" and t.iloc[1]["Hedge"] == "yes" and t.iloc[2]["Resize"] == "0 USD"
    else:
        assert labels and labels[0].startswith("**Recommended: resize") and not tables


def test_guard_hedge_covers_full_position():
    import pandas as pd
    from dg import orders
    p = {"symbol": "BTCUSD", "contract_value": 0.001, "maintenance_margin": 0.0025, "taker_fee": 0.0005}
    t = pd.date_range("2026-01-01", periods=400, freq="h", tz="UTC")
    c = pd.DataFrame({"time": t, "close": [90000 * (1 + 0.01 * ((i % 7) - 3)) for i in range(400)]})
    chain = pd.DataFrame([{"symbol": "P-BTC-80000", "kind": "put", "contract_type": "put_options", "strike": 80000.0,
                           "mark_price": 300.0, "mark_iv": 0.6, "ask": 310.0,
                           "expiry": pd.Timestamp.now(tz="UTC") + pd.Timedelta(days=2)}])
    g = orders.guard({"side": "long", "contracts": 5000, "price": 90000.0, "leverage": 25}, p, c, 10000, 0.02, chain=chain)
    assert g["action"] == "RESIZE"
    if g["hedge"]:
        assert g["hedge"]["contracts"] == 5000 and "Keep all 5000" in g["hedge"]["ticket"]["why"]
