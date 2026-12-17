"""12: full offline Demo-mode run of the 8-step flow completes without exceptions (no network)."""
import os
from pathlib import Path

import pytest

APP = str(Path(__file__).resolve().parents[1] / "app.py")


def test_flow_demo_offline_end_to_end(monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("DG_OFFLINE", "1")
    at = AppTest.from_file(APP, default_timeout=300)
    at.session_state["dg_flow_demo"] = True
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    seen = []
    for step in range(1, 9):
        seen.append(at.session_state["flow_step"])
        assert not at.exception, (step, [e.value for e in at.exception])
        if step < 8:
            nxt = [b for b in at.button if (b.key or "") == f"flow_next_{step}"]
            assert nxt and not nxt[0].disabled, f"next disabled at step {step}"
            nxt[0].click().run()
    assert seen == list(range(1, 9))
    assert at.session_state["flow_pp"]["baseline"]["trades"] > 0
    assert at.session_state["flow_stress"]["score"]["events"] >= 3
    assert at.session_state["flow_drift"]["state"] in ("WATCH", "ALERT")
    [b for b in at.button if (b.key or "").startswith("flow_choice_pause")][0].click().run()
    assert at.session_state["flow_choices"][-1]["executed"] == "nothing (advice only)"
    os.environ.pop("DG_OFFLINE", None)


def test_flow_real_paper_trades_feed_drift_watch(monkeypatch):
    """Outside demo mode: Passport -> replay all cached days (jump to end) -> drift watch on PAPER trades."""
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("DG_OFFLINE", "1")
    at = AppTest.from_file(APP, default_timeout=300)
    at.session_state["flow_step"] = 3
    at.run()
    [b for b in at.button if (b.key or "") == "flow_mkpp"][0].click().run()
    assert at.session_state["flow_pp"]["baseline"]["trades"] > 0
    at.session_state["flow_step"] = 5
    at.run()
    sl = [x for x in at.select_slider if (x.key or "") == "flow_pdays"][0]
    sl.set_value(sl.options[-1] if isinstance(sl.options[-1], int) else int(sl.options[-1])).run()
    [b for b in at.button if (b.key or "") == "flow_pjump"][0].click().run()
    assert not at.exception, [e.value for e in at.exception]
    n = len(at.session_state["flow_live_trades"])
    assert n >= 20, n
    at.session_state["flow_step"] = 6
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["flow_drift"]["badge"] == "PAPER"
    assert len(at.session_state["flow_drift"]["trades"]) == n
    os.environ.pop("DG_OFFLINE", None)
