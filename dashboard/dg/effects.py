"""
Visual effects for the dashboard (decorative only; meaning is always also written as text).

One custom Streamlit component (dg/fx_component/index.html) renders three effects:
  hero    liquid glowing cursor trail behind the Overview hero text (static glow on touch devices)
  bg      Strategy Health card background; a brief liquid ripple on an alert or allocation change
  spiral  liquid-glass 3D spiral whose colour and motion follow the selected replay point's health state

Rendering: Unicorn Studio's official SDK when a published scene ID is set in effects_config.json and the
dashboard is online; otherwise a built-in WebGL renderer; otherwise a static CSS gradient.
Only the state label, colour, level, allocation and a ripple counter reach the effect: never Delta keys or account data.
"""
import json
import os

import streamlit.components.v1 as components

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(os.path.dirname(HERE), "effects_config.json")
_fx = components.declare_component("dg_fx", path=os.path.join(HERE, "fx_component"))

STATES = {  # name -> (colour, motion level 0..1)
    "HEALTHY": ("#2dd4bf", 0.0),
    "WATCH": ("#f5a524", 0.5),
    "CRITICAL": ("#ef4444", 1.0),
}
ALLOWED_ARGS = {"kind", "effects_on", "offline", "height", "title", "subtitle", "state", "color", "level",
                "allocation", "ripple_id", "unicorn"}


def health_state(alloc_next, drift_state):
    """Health of one replay point. CRITICAL when the next trade is sized at 40% or less, WATCH when the drift
    check is in WATCH or size is reduced, else HEALTHY."""
    if alloc_next is not None and alloc_next <= 0.4 + 1e-9:
        return "CRITICAL"
    if drift_state == "WATCH" or (alloc_next is not None and alloc_next < 1.0 - 1e-9):
        return "WATCH"
    return "HEALTHY"


def replay_point(steps, i):
    """Summary of closed trade i (1-based) of an allocation.run() steps frame."""
    row = steps.iloc[i - 1]
    prev = steps.iloc[i - 2] if i > 1 else None
    state = health_state(float(row["alloc_next"]), row["state"])
    prev_state = health_state(float(prev["alloc_next"]), prev["state"]) if prev is not None else "HEALTHY"
    changed = bool(row["alloc_next"] != row["alloc_applied"])
    alert = bool(row["state"] == "WATCH" and (prev is None or prev["state"] != "WATCH"))
    return {"trade": int(i), "state": state, "color": STATES[state][0], "level": STATES[state][1],
            "allocation": float(row["alloc_next"]), "allocation_change": changed, "alert": alert,
            "state_changed": state != prev_state, "event": changed or alert, "note": row["note"],
            "recent_win_rate": row["recent_win_rate"]}


def last_event_id(steps, i):
    """Trade number of the latest alert / allocation change at or before i (drives the ripple)."""
    last = 0
    for k in range(1, i + 1):
        if replay_point(steps, k)["event"]:
            last = k
    return last


def load_config(path=CONFIG_PATH):
    try:
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f).get("unicorn", {})
    except (OSError, ValueError):
        cfg = {}
    return cfg


def unicorn_for(kind, cfg):
    sid = (cfg.get(f"{kind}_scene_id") or cfg.get("scene_id") or "").strip()
    return {"scene_id": sid, "variables": cfg.get("variables", {})} if sid else None


def fx(kind, key, effects_on=True, offline=False, cfg=None, **args):
    a = dict(kind=kind, effects_on=bool(effects_on), offline=bool(offline),
             unicorn=unicorn_for(kind, cfg or {}), **args)
    bad = set(a) - ALLOWED_ARGS
    if bad:
        raise ValueError(f"not allowed in the effect: {sorted(bad)}")
    return _fx(key=key, default=None, **a)
