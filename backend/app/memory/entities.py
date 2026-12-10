"""Entity memory: re-identify things across frames, count visits, measure dwell.

Re-identification is attribute-based (we have descriptions, not pixels):
a detection matches an existing entity of the same type when they share at
least one distinctive attribute and none conflict ("blue pickup truck" matches
"blue Ford F150 truck"; "red Ford F150" does not). Detections with no
distinctive attributes ("people moving between the cars") fall back to
spatio-temporal continuity: the most recent entity of that type in the same
zone within a few minutes.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Optional

from app.models import Detection

DISTINCTIVE = {
    "vehicle": ["color", "make", "model", "body", "plates"],
    "person": ["color", "garment"],
    "animal": [],
}
GENERIC_ROLES = {"person", None}
LEAVING = {"leaving", "exiting"}
# A visit ends when the entity is seen leaving, or after a long silence (a parked
# car is not re-seen on every patrol, so silence alone is weak evidence).
VISIT_GAP = timedelta(hours=6)
CONTINUITY = timedelta(minutes=5)      # attribute-less detections join a recent entity


@dataclass
class Visit:
    start: datetime
    end: datetime
    zones: list[str] = field(default_factory=list)
    frame_ids: list[int] = field(default_factory=list)
    closed: bool = False


@dataclass
class Entity:
    id: str
    type: str
    subtype: Optional[str]
    label: str
    attributes: dict[str, str]
    first_seen: datetime
    last_seen: datetime
    zone: str
    zone_since: datetime
    visits: list[Visit] = field(default_factory=list)
    sightings: list[dict[str, Any]] = field(default_factory=list)
    state: Optional[str] = None            # gates: open/closed
    state_since: Optional[datetime] = None
    alert_ids: list[str] = field(default_factory=list)

    @property
    def on_site(self) -> bool:
        return bool(self.visits) and not self.visits[-1].closed

    def visits_since(self, since: datetime) -> int:
        return sum(1 for v in self.visits if v.start >= since)

    def public(self, full: bool = False) -> dict[str, Any]:
        d = {
            "id": self.id, "type": self.type, "subtype": self.subtype, "label": self.label,
            "attributes": self.attributes, "first_seen": self.first_seen.isoformat(),
            "last_seen": self.last_seen.isoformat(), "zone": self.zone, "visit_count": len(self.visits),
            "sighting_count": len(self.sightings), "alert_ids": self.alert_ids,
            "visits": [{"start": v.start.isoformat(), "end": v.end.isoformat(), "zones": v.zones,
                        "frames": v.frame_ids[:50], "closed": v.closed} for v in self.visits],
        }
        if full:
            d["sightings"] = self.sightings[-200:]
        return d


@dataclass
class EntityUpdate:
    entity: Entity
    is_new_entity: bool
    is_new_visit: bool
    zone_dwell_min: float
    visit_dwell_min: float
    visit_count_24h: int
    state_min: float = 0.0


class EntityTracker:
    """Keeps every entity seen in a run, with timelines."""

    def __init__(self) -> None:
        self.entities: dict[str, Entity] = {}
        self._counters: dict[str, int] = {}

    # ---- matching --------------------------------------------------------
    def _new_id(self, typ: str) -> str:
        prefix = {"vehicle": "veh", "person": "per", "animal": "ani", "hazard": "haz", "gate": "gate"}.get(typ, "obj")
        self._counters[prefix] = self._counters.get(prefix, 0) + 1
        return f"{prefix}-{self._counters[prefix]}"

    @staticmethod
    def _compatible(e: Entity, d: Detection) -> tuple[bool, int]:
        """(no conflicting attribute, number of shared distinctive attributes)."""
        shared = 0
        for k in DISTINCTIVE.get(d.type, []):
            a, b = e.attributes.get(k), d.attributes.get(k)
            if a and b:
                if a != b:
                    return False, 0
                shared += 1
        ea, da = e.attributes.get("role"), d.attributes.get("role")
        if ea not in GENERIC_ROLES and da not in GENERIC_ROLES and ea != da:
            return False, 0
        if d.type == "vehicle" and e.subtype and d.subtype and "vehicle" not in (e.subtype, d.subtype):
            if e.subtype != d.subtype:
                return False, 0
        return True, shared

    def match(self, d: Detection, zone: str, ts: datetime, taken: set[str]) -> Optional[Entity]:
        if d.type in ("hazard", "gate"):  # one per (type, zone)
            return next((e for e in self.entities.values()
                         if e.type == d.type and e.zone == zone and (d.type == "gate" or e.subtype == d.subtype)), None)
        cands = [e for e in self.entities.values() if e.type == d.type and e.id not in taken]
        distinctive = any(d.attributes.get(k) for k in DISTINCTIVE.get(d.type, []))
        if distinctive:
            scored = []
            for e in cands:
                ok, shared = self._compatible(e, d)
                if ok and shared >= 1:
                    scored.append((shared, e.last_seen, e))
            if scored:
                return max(scored, key=lambda s: (s[0], s[1]))[2]
            return None
        # No distinctive attributes: continuity in space and time.
        if d.type == "animal":
            cands = [e for e in cands if e.subtype == d.subtype]
        recent = [e for e in cands if e.zone == zone and abs(ts - e.last_seen) <= CONTINUITY]
        return max(recent, key=lambda e: e.last_seen) if recent else None

    # ---- update ----------------------------------------------------------
    def observe(self, d: Detection, zone: str, ts: datetime, frame_id: int, taken: set[str]) -> EntityUpdate:
        """Attach a detection to an entity (creating one if needed) and update its timeline."""
        e = self.match(d, zone, ts, taken)
        is_new = e is None
        if e is None:
            e = Entity(id=self._new_id(d.type), type=d.type, subtype=d.subtype, label=d.label or d.type,
                       attributes=dict(d.attributes), first_seen=ts, last_seen=ts, zone=zone, zone_since=ts)
            if d.type == "hazard":
                e.label = f"{d.label} at {zone}"
            self.entities[e.id] = e
        else:
            # Learn richer attributes over time ("blue truck" -> "blue Ford F150 truck").
            before = len(e.attributes)
            for k, v in d.attributes.items():
                if k != "count":
                    e.attributes.setdefault(k, v)
            if len(e.attributes) > before and d.label and d.type not in ("hazard", "gate"):
                e.label = d.label
            if d.type == "hazard" and d.subtype == "fire":
                e.subtype = "fire"
        taken.add(e.id)

        latest = max(e.last_seen, ts)  # tolerate out-of-order timestamps
        new_visit = is_new or not e.on_site or (ts - e.last_seen) > VISIT_GAP
        if new_visit:
            if e.visits and not e.visits[-1].closed:
                e.visits[-1].closed = True
            e.visits.append(Visit(start=ts, end=ts))
            e.zone_since = ts
        visit = e.visits[-1]
        visit.end = max(visit.end, ts)
        if zone not in visit.zones:
            visit.zones.append(zone)
        visit.frame_ids.append(frame_id)
        if zone != e.zone and ts >= e.last_seen:
            e.zone, e.zone_since = zone, ts
        e.last_seen = latest

        state_min = 0.0
        if d.type == "gate":
            st = d.attributes.get("state")
            if st != e.state:
                e.state, e.state_since = st, ts
            e.attributes["state"] = st or ""
            e.label = f"{zone.replace('_', ' ')} gate"
            state_min = (ts - (e.state_since or ts)).total_seconds() / 60
        if d.action in LEAVING:
            visit.closed = True
        d.entity_id = e.id
        e.sightings.append({"ts": ts.isoformat(), "frame_id": frame_id, "zone": zone, "action": d.action,
                            "text": d.text[:120]})
        return EntityUpdate(
            entity=e, is_new_entity=is_new, is_new_visit=new_visit,
            zone_dwell_min=max(0.0, (ts - e.zone_since).total_seconds() / 60),
            visit_dwell_min=max(0.0, (visit.end - visit.start).total_seconds() / 60),
            visit_count_24h=e.visits_since(ts - timedelta(hours=24)), state_min=state_min,
        )

    def tracked(self) -> list[Entity]:
        """Entities worth showing (people, vehicles, animals, hazards, gates)."""
        return sorted(self.entities.values(), key=lambda e: e.first_seen)
