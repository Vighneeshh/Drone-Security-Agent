"""Tools the Q&A agent can call. Each returns compact, citeable JSON (frame ids + times)."""
from __future__ import annotations

from collections import Counter
from typing import Any, Callable, Optional

from app.index.semantic import SemanticSearch
from app.index.store import Store
from app.memory.entities import EntityTracker

SEV_ORDER = ["INFO", "LOW", "MEDIUM", "HIGH", "CRITICAL"]


def _frame_brief(f: dict) -> dict:
    return {"frame_id": f["frame_id"], "time": f["ts"][11:16], "date": f["ts"][:10], "zone": f["zone_name"],
            "description": f["description"], "objects": f["labels"]}


class AgentTools:
    def __init__(self, run_id: str, store: Store, search: SemanticSearch, tracker: Optional[EntityTracker],
                 summary_fn: Callable[[], dict]):
        self.run_id, self.store, self.search, self.tracker, self.summary_fn = run_id, store, search, tracker, summary_fn

    # Each method is a tool. Docstrings double as tool descriptions for the LLM.
    def list_objects(self) -> dict[str, Any]:
        """All distinct objects seen in the video with counts, first/last time and entity count."""
        rows = self.store.object_counts(self.run_id)
        by_type = Counter()
        for r in rows:
            by_type[r["object_type"]] += r["n"]
        return {"by_type": dict(by_type),
                "objects": [{"label": r["label"], "type": r["object_type"], "sightings": r["n"],
                             "first": r["first"][11:16], "last": r["last"][11:16]} for r in rows[:40]]}

    def query_frames(self, object: Optional[str] = None, zone: Optional[str] = None,
                     time_from: Optional[str] = None, time_to: Optional[str] = None) -> dict[str, Any]:
        """Indexed frames filtered by object (e.g. 'truck', 'person'), zone id and ISO time range."""
        frames = self.store.query_frames(self.run_id, ts_from=time_from, ts_to=time_to, obj=object, zone=zone,
                                         limit=60)
        return {"count": len(frames), "frames": [_frame_brief(f) for f in frames[:30]]}

    def search_frames(self, query: str) -> dict[str, Any]:
        """Natural-language search over frames, e.g. 'anyone near the garage at night'."""
        r = self.search.search(self.run_id, query, limit=10)
        return {"understood": r["understood"], "count": r["total"], "frames": [_frame_brief(f) for f in r["results"]]}

    def get_alerts(self, min_severity: str = "LOW") -> dict[str, Any]:
        """Alerts raised so far at or above a severity, with recommendations and frame ids."""
        floor = SEV_ORDER.index(min_severity.upper()) if min_severity.upper() in SEV_ORDER else 0
        alerts = [a for a in self.store.alerts(self.run_id) if SEV_ORDER.index(a["severity"]) >= floor]
        return {"count": len(alerts), "alerts": [
            {"severity": a["severity"], "title": a["title"], "message": a["message"], "time": a["first_ts"][11:16],
             "zone": a["zone_id"], "frame_ids": a["frame_ids"][:6], "recommendation": a["recommendation"],
             "assessment": a.get("assessment", "")} for a in alerts]}

    def entity_history(self, query: str) -> dict[str, Any]:
        """Timeline of tracked entities whose label matches the query, e.g. 'F150', 'hoodie'."""
        q = [w for w in query.lower().replace("-", "").split() if len(w) > 1]
        ents = self.store.entities(self.run_id)
        hits = [e for e in ents if all(w in (e["label"] + " " + " ".join(e["attributes"].values())).lower().replace("-", "")
                                       for w in q)] if q else ents
        hits.sort(key=lambda e: -e["visit_count"])
        return {"count": len(hits), "entities": [
            {"id": e["id"], "label": e["label"], "visits": e["visit_count"],
             "visit_times": [v["start"][11:16] + "-" + v["end"][11:16] for v in e["visits"]],
             "zones": sorted({z for v in e["visits"] for z in v["zones"]}),
             "first_frames": [f for v in e["visits"] for f in v["frames"][:1]]} for e in hits[:10]]}

    def summarize_video(self) -> dict[str, Any]:
        """The current one-sentence and detailed summary of the whole video."""
        return self.summary_fn()

    def registry(self) -> dict[str, Callable]:
        return {"list_objects": self.list_objects, "query_frames": self.query_frames,
                "search_frames": self.search_frames, "get_alerts": self.get_alerts,
                "entity_history": self.entity_history, "summarize_video": self.summarize_video}


TOOL_SPECS = """Available tools (call one at a time):
- list_objects(): all distinct objects seen, with counts and first/last times.
- query_frames(object?, zone?, time_from?, time_to?): frames by object word ('truck','person','van','dog'), zone id
  (main_gate, garage, generator, parking, roof, garden, perimeter) and ISO time range ('2026-12-09T22:00:00').
- search_frames(query): natural-language frame search ('anyone near the garage at night').
- get_alerts(min_severity?): alerts with recommendations. min_severity in INFO|LOW|MEDIUM|HIGH|CRITICAL.
- entity_history(query): visit timeline of tracked people/vehicles matching words ('F150', 'red jacket').
- summarize_video(): the overall summary."""
