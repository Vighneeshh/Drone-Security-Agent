"""Analyzer interface: frame description in, structured detections out."""
from __future__ import annotations

from typing import Protocol

from app.models import Detection


class Analyzer(Protocol):
    """Anything that turns a frame description into detections.

    Implementations: OfflineAnalyzer (rules/regex, no network) and
    HybridAnalyzer (offline first, LLM only for hard frames).
    """

    def analyze(self, description: str) -> tuple[list[Detection], str]:
        """Return (detections, source) where source is 'offline' | 'llm' | 'cache'."""
        ...


def make_label(d: Detection) -> str:
    """Human-readable label used in logs, e.g. 'blue Ford F150 truck'."""
    a = d.attributes
    if d.type == "vehicle":
        parts = [a.get("color"), a.get("make"), a.get("model")]
        if not a.get("model"):
            parts.append(a.get("body") if a.get("body") and a["body"] != "pickup" else (d.subtype or "vehicle"))
            if a.get("body") == "pickup":
                parts[-1] = "pickup truck"
        elif d.subtype in ("truck", "van"):
            parts.append(d.subtype)
        return " ".join(p for p in parts if p) or "vehicle"
    if d.type == "person":
        role = a.get("role", "person")
        garment = " ".join(p for p in [a.get("color"), a.get("garment")] if p)
        base = f"{role} in {garment}" if garment else (role if role != "person" else "unidentified person")
        return f"{a['count']} × {base}" if a.get("count") and a["count"] != "1" else base
    if d.type == "animal":
        return d.subtype or "animal"
    if d.type == "hazard":
        if d.subtype == "fire":
            return "fire with " + (a.get("intensity", "") + " smoke").strip() if a.get("intensity") else "fire"
        return " ".join(p for p in [a.get("intensity"), d.subtype] if p)
    if d.type == "gate":
        return f"gate {a.get('state', '')}".strip()
    return d.subtype or d.type
