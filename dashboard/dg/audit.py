"""Append-only JSONL audit trail of allocation changes (deduplicated by stream + trade number)."""
import json
import os
from datetime import datetime, timezone


def append_changes(path, stream, origin, changes):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    seen = set()
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                    seen.add((r["stream"], r["trade"], r["to"]))
                except (ValueError, KeyError):
                    pass
    added = 0
    with open(path, "a", encoding="utf-8") as f:
        for c in changes:
            if "trade" not in c or (stream, c["trade"], c["to"]) in seen:
                continue
            f.write(json.dumps({"logged_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                "stream": stream, "data_origin": origin, **c}, default=float) + "\n")
            added += 1
    return added


def read(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]
