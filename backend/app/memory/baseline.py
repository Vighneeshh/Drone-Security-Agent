"""Normal-pattern learning: when is each object type usually seen on this property?

Built offline from 7 simulated 'history' days (scripts/build_baseline.py runs the
same perception + zone fusion over them) into counts[type][zone][hour]. At run
time we ask: how common is this type at this hour? Rare -> anomaly, with an
explanation such as "vehicles are normally seen 07:00-19:00".

Deliberately NOT updated online during a run: if it were, a repeat intruder would
gradually teach the agent that 2 a.m. visits are normal.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

KERNEL = (0.25, 0.5, 0.25)  # smooth over neighbouring hours
ALPHA = 0.05                # Laplace prior per hour
TYPES = ("person", "vehicle", "animal")


@dataclass
class BaselineVerdict:
    anomalous: bool
    score: float           # 0 (typical) .. 1 (never seen at this hour)
    rate: float            # smoothed share of this type's sightings in this hour
    normal_hours: str      # e.g. "07:00-19:00"
    zone_seen_before: bool
    explanation: str


class Baseline:
    def __init__(self, counts: dict[str, dict[str, list[int]]], days: int):
        self.counts = counts
        self.days = days

    # ---- persistence -----------------------------------------------------
    @classmethod
    def load(cls, path: Path) -> "Baseline":
        if not path.exists():
            return cls({}, 0)
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls(raw["counts"], raw["days"])

    def save(self, path: Path) -> None:
        path.write_text(json.dumps({"days": self.days, "counts": self.counts}, indent=1), encoding="utf-8")

    @classmethod
    def learn(cls, sightings: list[tuple[str, str, int]], days: int) -> "Baseline":
        """sightings: (type, zone, hour) for every detection in the history days."""
        counts: dict[str, dict[str, list[int]]] = {}
        for typ, zone, hour in sightings:
            if typ not in TYPES:
                continue
            counts.setdefault(typ, {}).setdefault(zone, [0] * 24)[hour] += 1
        return cls(counts, days)

    # ---- queries ---------------------------------------------------------
    def type_hist(self, typ: str) -> list[int]:
        h = [0] * 24
        for zone_counts in self.counts.get(typ, {}).values():
            h = [a + b for a, b in zip(h, zone_counts)]
        return h

    def normal_hours(self, typ: str) -> str:
        hist = self.type_hist(typ)
        hours = [h for h, c in enumerate(hist) if c > 0]
        if not hours:
            return "never"
        return f"{min(hours):02d}:00-{(max(hours) + 1) % 24:02d}:00"

    def check(self, typ: str, zone: str, hour: int, threshold: float = 0.8) -> BaselineVerdict:
        hist = self.type_hist(typ)
        total = sum(hist)
        if total < 10:  # not enough history to judge
            return BaselineVerdict(False, 0.0, 0.0, "unknown", True, "not enough history")
        smoothed = sum(w * hist[(hour + o) % 24] for w, o in zip(KERNEL, (-1, 0, 1)))
        rate = (smoothed + ALPHA) / (total + 24 * ALPHA)
        # Activity envelope: the span of hours in which this type has ever been seen.
        # History is sparse (a week), so "inside the envelope" counts as normal even
        # if that exact hour had no sightings; outside it, rarity decides.
        active = [h for h, c in enumerate(hist) if c > 0]
        inside = active[0] <= hour <= active[-1]
        score = 0.0 if inside else max(0.0, 1.0 - rate / (1 / 24))
        zone_seen = sum(self.counts.get(typ, {}).get(zone, [])) > 0
        normal = self.normal_hours(typ)
        anomalous = score >= threshold
        plural = {"person": "people", "vehicle": "vehicles", "animal": "animals"}.get(typ, typ)
        if anomalous:
            expl = f"{plural} are normally seen {normal} (learned from {self.days} days); this sighting is at {hour:02d}:xx"
        else:
            expl = f"{plural} at {hour:02d}:xx is within the normal pattern ({normal})"
        return BaselineVerdict(anomalous, round(score, 3), round(rate, 4), normal, zone_seen, expl)

    def summary(self) -> dict:
        return {t: {"normal_hours": self.normal_hours(t), "hist": self.type_hist(t)} for t in TYPES}
