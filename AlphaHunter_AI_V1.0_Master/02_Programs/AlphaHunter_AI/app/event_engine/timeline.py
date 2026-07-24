from __future__ import annotations
from collections import defaultdict
from datetime import datetime, timedelta

def build_timeline(events: list[dict]) -> list[dict]:
    ordered = sorted(events, key=lambda x: x["available_time"])
    history = defaultdict(list)
    result = []
    for event in ordered:
        dt = datetime.fromisoformat(event["available_time"].replace("Z", "+00:00"))
        prior = [
            x for x in history[event["event_code"]]
            if dt - x <= timedelta(days=30)
        ]
        event = dict(event)
        event["repeat_count_30d"] = len(prior)
        history[event["event_code"]] = prior + [dt]
        result.append(event)
    return result
