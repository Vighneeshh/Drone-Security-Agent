"""Natural-language frame search: "anyone near the garage at night?"

Hybrid retrieval, so it works with or without an API key:
 1. Query understanding (deterministic): pull out zone, object type and time of
    day ("night" = 22:00-06:00) and turn them into SQL filters.
 2. Recall: SQLite FTS5 (BM25, porter stemming) over description + labels, with
    a small synonym map ("truck" ~ "pickup", "F150").
 3. Rerank (LLM mode only): cosine similarity between Gemini embeddings of the
    query and the candidate frames.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Optional

import numpy as np

from app.index.store import Store
from app.ingest.telemetry import PropertyMap
from app.llm.client import LLMClient

TIME_WORDS = {
    "night": ("22:00", "06:00"), "midnight": ("23:00", "01:30"), "overnight": ("22:00", "06:00"),
    "morning": ("06:00", "12:00"), "afternoon": ("12:00", "18:00"), "evening": ("18:00", "22:00"),
    "dark": ("19:00", "06:00"), "late": ("22:00", "06:00"),
}
OBJECT_WORDS = {
    "person": "person", "people": "person", "anyone": "person", "someone": "person", "intruder": "person",
    "man": "person", "woman": "person", "human": "person",
    "vehicle": "vehicle", "vehicles": "vehicle", "car": "vehicle", "cars": "vehicle", "truck": "truck",
    "trucks": "truck", "pickup": "truck", "van": "van", "f150": "truck",
    "animal": "animal", "dog": "dog", "cat": "cat", "fox": "fox",
    "smoke": "hazard", "fire": "hazard", "gate": "gate",
}
SYNONYMS = {"truck": ["truck", "pickup", "f150", "lorry"], "person": ["person", "people", "figure", "man", "woman"],
            "car": ["car", "sedan", "hatchback", "corolla", "civic"], "fire": ["fire", "flames", "smoke"],
            "loitering": ["loitering", "standing", "pacing"], "suspicious": ["trying", "latch", "crouching",
                                                                           "flashlight", "headlights"]}
STOP = {"the", "a", "an", "at", "in", "on", "of", "to", "is", "was", "were", "any", "anything", "show", "me",
        "all", "find", "near", "around", "there", "did", "do", "what", "which", "when", "where", "who", "with",
        "events", "event", "frames", "frame", "seen", "see", "last", "today", "yesterday", "and", "or", "for",
        "by", "from", "has", "have", "been", "it", "this", "that", "are", "be", "how", "many", "times"}


def understand(query: str, pmap: PropertyMap) -> dict[str, Any]:
    """Extract structured filters from a natural-language query."""
    q = query.lower()
    out: dict[str, Any] = {"zone": None, "object": None, "window": None, "terms": []}
    for z in pmap.zones:
        if z.name.lower() in q or z.id.replace("_", " ") in q:
            out["zone"] = z.id
    if out["zone"] is None:
        out["zone"] = pmap.zone_from_text(q) if any(w in q for w in ("garage", "gate", "parking", "roof",
                                                                     "garden", "generator", "fence", "perimeter")) else None
    for w, win in TIME_WORDS.items():
        if re.search(rf"\b{w}\b", q):
            out["window"] = win
            break
    m = re.search(r"(\d{1,2}):?(\d{2})?\s*(?:-|to|and)\s*(\d{1,2}):?(\d{2})?", q)
    if m:
        out["window"] = (f"{int(m.group(1)):02d}:{m.group(2) or '00'}", f"{int(m.group(3)):02d}:{m.group(4) or '00'}")
    for w in re.findall(r"[a-z0-9\-]+", q):
        if w in OBJECT_WORDS and out["object"] is None:
            out["object"] = OBJECT_WORDS[w]
        if w not in STOP and len(w) > 2:
            out["terms"].append(w)
    return out


def _in_window(ts: str, win: tuple[str, str]) -> bool:
    t = datetime.fromisoformat(ts)
    m = t.hour * 60 + t.minute
    a = int(win[0][:2]) * 60 + int(win[0][3:])
    b = int(win[1][:2]) * 60 + int(win[1][3:])
    return a <= m < b if a <= b else (m >= a or m < b)


class SemanticSearch:
    def __init__(self, store: Store, pmap: PropertyMap, llm: Optional[LLMClient] = None):
        self.store, self.pmap, self.llm = store, pmap, llm

    def search(self, run_id: str, query: str, limit: int = 12) -> dict[str, Any]:
        u = understand(query, self.pmap)
        zone_word_ids = {z.id for z in self.pmap.zones}
        terms = [t for t in u["terms"] if t not in TIME_WORDS and t.replace(" ", "_") not in zone_word_ids
                 and t not in ("garage", "gate", "parking", "roof", "garden", "generator", "fence", "perimeter")]
        expanded = sorted({s for t in terms for s in SYNONYMS.get(t, [t])})
        candidates = self.store.query_frames(run_id, obj=u["object"] if u["object"] not in ("hazard",) else None,
                                             zone=u["zone"], limit=2000)
        if u["object"] == "hazard":
            candidates = [f for f in candidates if any(d["type"] == "hazard" for d in f["detections"])]
        if u["window"]:
            candidates = [f for f in candidates if _in_window(f["ts"], u["window"])]
        # Keep only frames with something in them unless the query is about emptiness.
        candidates = [f for f in candidates if f["detections"] or f["alert_count"]] or candidates
        scores: dict[int, float] = {}
        if expanded:
            match = " OR ".join(f'"{t}"' for t in expanded)
            for fid, s in self.store.fts(run_id, match, limit=500):
                scores[fid] = -s  # bm25: lower is better
        method = "filters+bm25"
        ranked = sorted(candidates, key=lambda f: (-(scores.get(f["frame_id"], 0.0)), f["ts"]))
        if self.llm and self.llm.enabled and ranked:
            pool = ranked[:40]
            vecs = self.llm.embed([query] + [f"{f['ts'][11:16]} {f['zone_name']}: {f['description']}" for f in pool])
            if vecs:
                q = np.array(vecs[0])
                m = np.array(vecs[1:])
                sims = m @ q / (np.linalg.norm(m, axis=1) * np.linalg.norm(q) + 1e-9)
                bm = np.array([scores.get(f["frame_id"], 0.0) for f in pool])
                bm = bm / (bm.max() or 1.0)
                combined = 0.7 * sims + 0.3 * bm
                ranked = [pool[i] for i in np.argsort(-combined)] + ranked[40:]
                method = "filters+bm25+embeddings"
        return {"query": query, "understood": u | {"terms": expanded}, "method": method,
                "total": len(ranked), "results": ranked[:limit]}
