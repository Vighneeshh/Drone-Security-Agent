"""HybridAnalyzer: offline parser first, LLM only for frames the parser finds hard.

The same cost-aware cascade as for real video (cheap detector -> VLM on change):
most frames are routine ("garage doors closed", "white Toyota Corolla parking")
and the regex parser handles them in microseconds. The LLM is called only when
the parser is unsure: hedged or ambiguous text, groups of people, or text that
mentions things the parser has no vocabulary for.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.llm.client import LLMClient
from app.models import Detection
from app.perception.base import make_label
from app.perception.offline import HEDGES, OfflineAnalyzer, normalize

QUIET_WORDS = {"no", "empty", "clear", "quiet", "intact", "closed", "nobody", "normal", "shut", "off"}
SYSTEM = """You are the perception module of a drone security system watching a fixed property.
Extract every physical object or hazard mentioned in a frame description as structured detections.
Rules:
- Only include things actually present (ignore negations like "no smoke", "nobody around").
- Vehicles: give color, make, model if stated (normalise e.g. "F-150" -> "F150"), subtype one of car|truck|van|suv|motorcycle|bus.
- People: role (person, staff member, guard, courier, gardener, worker, driver, intruder), clothing color and garment.
- Group mentions ("two people") with individual descriptions become separate detections.
- Hazards: subtype smoke or fire. Gates: type gate with state open or closed.
- If the description is uncertain ("possibly", "blurry"), return ONE detection with confidence <= 0.4.
- threat_cue: if the text shows behaviour a security guard would find suspicious (forcing entry,
  climbing/scaling, face covered, lights off at night, trying handles, no plates), put a 2-5 word
  description of the cue; otherwise null.
- Synonyms: a barrier/boom gate counts as a gate; a ute/pickup counts as a truck.
- Do not invent attributes that are not in the text."""


class LLMDetection(BaseModel):
    type: Literal["person", "vehicle", "animal", "hazard", "gate", "object"]
    subtype: Optional[str] = None
    color: Optional[str] = None
    make: Optional[str] = None
    model: Optional[str] = None
    role: Optional[str] = None
    garment: Optional[str] = None
    state: Optional[str] = None
    action: Optional[str] = None
    threat_cue: Optional[str] = None
    confidence: float = Field(default=0.9, ge=0, le=1)


class LLMFrame(BaseModel):
    detections: list[LLMDetection]


class HybridAnalyzer:
    """Routes each frame: offline parser by default, LLM when the parser is likely wrong."""

    name = "hybrid"

    def __init__(self, llm: LLMClient, vocab_path: Optional[Path] = None):
        self.llm = llm
        self.offline = OfflineAnalyzer()
        self.stats = {"frames": 0, "llm_frames": 0, "offline_frames": 0}
        self.vocab: set[str] = set()
        if vocab_path and vocab_path.exists():
            self.vocab = set(json.loads(vocab_path.read_text(encoding="utf-8")))

    def unknown_words(self, text: str) -> list[str]:
        """Content words the parser's vocabulary has never seen (novelty signal)."""
        return [w for w in re.findall(r"[a-z][a-z\-]+", normalize(text)) if len(w) > 2 and w not in self.vocab]

    def is_hard(self, text: str, dets: list[Detection]) -> bool:
        t = normalize(text)
        if not t:
            return False
        if any(h in t for h in HEDGES) or " or " in t:
            return True
        if any(d.confidence < 0.6 or d.attributes.get("count", "1") != "1" for d in dets):
            return True
        if self.vocab and self.unknown_words(t):
            return True  # unfamiliar wording: the regex parser is probably missing something
        return not dets and len(t.split()) > 4 and not (set(t.split()) & QUIET_WORDS)

    def analyze(self, description: str) -> tuple[list[Detection], str]:
        self.stats["frames"] += 1
        dets, _ = self.offline.analyze(description)
        if not self.llm.enabled or not self.is_hard(description, dets):
            self.stats["offline_frames"] += 1
            return dets, "offline"
        out = self.llm.json("perception.v1", SYSTEM, f"Frame description: {description!r}", LLMFrame)
        if out is None:
            self.stats["offline_frames"] += 1
            return dets, "offline"
        self.stats["llm_frames"] += 1
        return [self._to_detection(d, description) for d in out["detections"]], "llm"

    @staticmethod
    def _to_detection(d: dict, text: str) -> Detection:
        attrs = {k: str(d[k]).strip() for k in ("color", "make", "model", "role", "garment", "state", "threat_cue")
                 if d.get(k)}
        if "color" in attrs:
            attrs["color"] = attrs["color"].lower().replace("gray", "grey")
        if "model" in attrs:
            attrs["model"] = attrs["model"].upper().replace("-", "") if attrs["model"].lower().startswith("f") else attrs["model"]
        if "garment" in attrs:
            attrs["garment"] = attrs["garment"].lower().rstrip("s") if attrs["garment"].lower() != "overalls" else "overalls"
        if d["type"] == "person":
            attrs.setdefault("role", "person")
            attrs["role"] = attrs["role"].lower()
        det = Detection(type=d["type"], subtype=(d.get("subtype") or None), attributes=attrs,
                        action=d.get("action"), confidence=float(d.get("confidence", 0.9)), text=normalize(text))
        det.label = make_label(det)
        return det
