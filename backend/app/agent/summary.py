"""Video summaries: a one-sentence summary plus a short narrative.

Built from the hierarchical context (hourly digests), alert list and entity
memory, so the summary reflects the WHOLE video, not just the last frames.
"""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel

from app.index.store import Store
from app.llm.client import LLMClient
from app.memory.context import ContextManager
from app.memory.entities import EntityTracker

SEV = ["INFO", "LOW", "MEDIUM", "HIGH", "CRITICAL"]
SYSTEM = """You summarise a day of autonomous drone security patrol for a property owner.
Write: (1) ONE sentence (max 35 words) capturing what matters most; (2) a 3-6 sentence narrative in
time order naming specific times, zones and entities; (3) up to 5 key incidents as short bullets.
Be factual: only use the facts given. Mention when the day was quiet."""


class Summary(BaseModel):
    one_sentence: str
    detailed: str
    key_incidents: list[str]


def summarize(run_id: str, store: Store, tracker: Optional[EntityTracker], context: Optional[ContextManager],
              llm: Optional[LLMClient], title: str = "") -> dict[str, Any]:
    stats = store.stats(run_id)
    alerts = store.alerts(run_id)
    alerts.sort(key=lambda a: (-SEV.index(a["severity"]), a["first_ts"]))
    ents = tracker.tracked() if tracker else []
    people = [e for e in ents if e.type == "person"]
    vehicles = [e for e in ents if e.type == "vehicle"]
    repeat = [e for e in ents if len(e.visits) > 1 and e.type in ("person", "vehicle")]
    facts = {
        "title": title, "frames": stats["frames"], "from": stats["from"], "to": stats["to"],
        "alerts": [f"{a['first_ts'][11:16]} [{a['severity']}] {a['message']}" for a in alerts[:15]],
        "entities": [f"{e.label}: {len(e.visits)} visit(s) at " + ", ".join(v.start.strftime('%H:%M') for v in e.visits)
                     for e in (people + vehicles)[:25]],
        "digest": context.day_digest() if context else "",
    }
    if llm and llm.enabled and stats["frames"]:
        prompt = "\n".join([f"Video: {title}", f"Frames: {facts['frames']} from {facts['from']} to {facts['to']}",
                            "ALERTS:", *facts["alerts"], "ENTITIES:", *facts["entities"],
                            "HOURLY DIGEST:", facts["digest"][-4000:]])
        out = llm.json("summary.v1", SYSTEM, prompt, Summary)
        if out:
            return out | {"mode": "llm", "stats": stats}

    # ---- offline template
    span = f"{stats['from'][11:16]}–{stats['to'][11:16]}" if stats["frames"] else "no frames"
    zones = len({f["zone"] for f in store.query_frames(run_id, limit=5000)})
    if alerts:
        top = alerts[0]
        tail = (f"{len(alerts)} alert(s) were raised, the most serious a {top['severity']} "
                f"'{top['title'].lower()}' at {top['first_ts'][11:16]} ({top['message'].rstrip('.')})")
    else:
        tail = "nothing required attention"
    one = (f"Across {stats['frames']} frames ({span}) covering {zones} zones the drone tracked {len(people)} people "
           f"and {len(vehicles)} vehicles; {tail}")
    detailed = []
    if repeat:
        detailed.append("Repeat visitors: " + "; ".join(
            f"{e.label} ({len(e.visits)} visits: {', '.join(v.start.strftime('%H:%M') for v in e.visits)})"
            for e in repeat[:4]) + ".")
    by_time = sorted(alerts, key=lambda a: a["first_ts"])
    if by_time:
        detailed.append("Timeline: " + " → ".join(f"{a['first_ts'][11:16]} {a['title']} ({a['severity']})"
                                                   for a in by_time[:8]) + ".")
    detailed.append(f"Routine activity: {', '.join(e.label for e in (vehicles + people)[:6]) or 'none'}.")
    return {"one_sentence": one + ".", "detailed": " ".join(detailed),
            "key_incidents": [a["message"] for a in alerts[:5]], "mode": "offline", "stats": stats}
