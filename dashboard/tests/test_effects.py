import json

import pytest

from dg import allocation, effects


def test_health_state_mapping():
    assert effects.health_state(1.0, "OK") == "HEALTHY"
    assert effects.health_state(1.0, "WATCH") == "WATCH"
    assert effects.health_state(0.7, "OK") == "WATCH"
    assert effects.health_state(0.4, "WATCH") == "CRITICAL"
    assert effects.health_state(0.0, "OK") == "CRITICAL"
    assert {k: v[0] for k, v in effects.STATES.items()} == {"HEALTHY": "#2dd4bf", "WATCH": "#f5a524", "CRITICAL": "#ef4444"}


def test_replay_points_follow_allocation_path():
    steps, ch = allocation.run(allocation.scenario("deterioration"))
    cut70, cut40 = ch[0]["trade"], ch[1]["trade"]
    assert effects.replay_point(steps, 30)["state"] == "HEALTHY"
    p = effects.replay_point(steps, cut70)
    assert p["allocation_change"] and p["event"] and p["allocation"] == 0.7 and p["state"] == "WATCH"
    assert effects.replay_point(steps, cut40)["state"] == "CRITICAL"
    assert effects.replay_point(steps, len(steps))["state"] == "HEALTHY"           # recovered to 100%
    assert effects.last_event_id(steps, cut70) == cut70
    assert effects.last_event_id(steps, cut70 + 1) == cut70
    assert effects.last_event_id(steps, 5) == 0


def test_false_alarm_replay_never_leaves_healthy_allocation():
    steps, _ = allocation.run(allocation.scenario("short_streak"))
    assert all(effects.replay_point(steps, i)["allocation"] == 1.0 for i in range(1, len(steps) + 1))


def test_effect_args_whitelist_blocks_account_data(monkeypatch):
    sent = {}
    monkeypatch.setattr(effects, "_fx", lambda **kw: sent.update(kw))
    effects.fx("spiral", key="k", state="WATCH", color="#f5a524", level=0.5, allocation=0.7)
    assert set(sent) - {"key", "default"} <= effects.ALLOWED_ARGS
    for bad in ("api_key", "fills", "positions", "secret"):
        with pytest.raises(ValueError):
            effects.fx("spiral", key="k", **{bad: "x"})


def test_unicorn_config(tmp_path):
    assert effects.unicorn_for("spiral", {}) is None
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"unicorn": {"scene_id": "abc", "spiral_scene_id": "sp1", "variables": {"color": "c"}}}))
    cfg = effects.load_config(str(p))
    assert effects.unicorn_for("spiral", cfg) == {"scene_id": "sp1", "variables": {"color": "c"}}
    assert effects.unicorn_for("hero", cfg)["scene_id"] == "abc"
    assert effects.load_config(str(tmp_path / "missing.json")) == {}
