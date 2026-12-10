"""Context management for long videos.

Two levels, so the LLM never needs the full frame history:
  * a rolling window of the last N frame summaries (short-term memory), and
  * hierarchical digests: one per hour, rolled up into a day digest (long-term).
The digests are built deterministically; the LLM reads them, it does not create them.
"""
from __future__ import annotations

from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class HourDigest:
    hour: str                                  # "2026-12-09T23"
    frames: int = 0
    objects: Counter = field(default_factory=Counter)
    zones: Counter = field(default_factory=Counter)
    alerts: list[str] = field(default_factory=list)
    notable: list[str] = field(default_factory=list)

    def text(self) -> str:
        objs = ", ".join(f"{n} {k}" for k, n in self.objects.most_common()) or "nothing"
        s = f"[{self.hour[-2:]}:00] {self.frames} frames; saw {objs}."
        if self.notable:
            s += " Notable: " + "; ".join(self.notable[:4]) + "."
        if self.alerts:
            s += " Alerts: " + "; ".join(self.alerts[:4]) + "."
        return s


class ContextManager:
    def __init__(self, window: int = 15):
        self.window: deque[str] = deque(maxlen=window)
        self.hours: dict[str, HourDigest] = {}

    def add_frame(self, ts: datetime, zone_name: str, labels: list[str], logs: list[str]) -> None:
        line = f"{ts:%H:%M} @ {zone_name}: " + (", ".join(labels) if labels else "quiet")
        self.window.append(line)
        key = ts.strftime("%Y-%m-%dT%H")
        hd = self.hours.setdefault(key, HourDigest(hour=key))
        hd.frames += 1
        hd.zones[zone_name] += 1
        for lbl in labels:
            hd.objects[lbl] += 1
        if labels:
            note = f"{ts:%H:%M} {', '.join(labels)} at {zone_name}"
            if note not in hd.notable:
                hd.notable.append(note)

    def add_alert(self, ts: datetime, text: str) -> None:
        key = ts.strftime("%Y-%m-%dT%H")
        self.hours.setdefault(key, HourDigest(hour=key)).alerts.append(text)

    def recent(self) -> str:
        return "\n".join(self.window)

    def day_digest(self, max_hours: int = 30) -> str:
        """Hour-by-hour digest, skipping quiet hours, for summaries and Q&A."""
        lines = [h.text() for k, h in sorted(self.hours.items()) if h.objects or h.alerts]
        return "\n".join(lines[-max_hours:])

    def snapshot(self) -> dict[str, Any]:
        return {"recent": list(self.window), "hours": [h.text() for _, h in sorted(self.hours.items())]}
