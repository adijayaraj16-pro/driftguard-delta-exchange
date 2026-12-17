"""Journey log: one line per event, from pre-trade check to order to in-trade guard.

Each event answers the guidelines' five questions: what the trader did, what DriftGuard detected,
the decision, why, and the action. Stored as JSON lines (git-ignored) so it survives a page refresh.
"""
import json
import os
import time

STAGES = ("SETUP", "PRE-TRADE", "ORDER", "IN-TRADE", "DRIFT")
FIELDS = ("time", "stage", "trader_did", "detected", "decision", "why", "action")


def path(root):
    return os.path.join(root, "data", "journal.jsonl")


def add(p, stage, trader_did, detected, decision, why, action, now=None):
    if stage not in STAGES:
        raise ValueError(f"unknown stage {stage}")
    ev = {"time": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(time.time() if now is None else now)), "stage": stage,
          "trader_did": str(trader_did), "detected": str(detected), "decision": str(decision), "why": str(why),
          "action": str(action)}
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(ev, ensure_ascii=False) + "\n")
    return ev


def read(p, last=200):
    if not os.path.exists(p):
        return []
    out = []
    with open(p, encoding="utf-8") as fh:
        for line in fh:
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out[-last:]


def clear(p):
    if os.path.exists(p):
        os.remove(p)
