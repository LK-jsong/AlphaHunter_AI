from __future__ import annotations
import json
from pathlib import Path

class EventTaxonomy:
    def __init__(self, path: Path):
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.version = raw["version"]
        self.events = {}
        for category in raw["categories"]:
            for event in category["events"]:
                self.events[event["code"]] = {
                    **event,
                    "category_code": category["code"],
                    "category_name": category["name"],
                }

    def get(self, event_code: str) -> dict:
        if event_code not in self.events:
            raise KeyError(f"Unknown event code: {event_code}")
        return self.events[event_code]
