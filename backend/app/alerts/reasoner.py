"""Layer 2: reasoning over context for MEDIUM+ alerts.

The rule says WHAT fired. The reasoner explains WHY it matters, using memory the
rule cannot see: the entity's earlier visits, what happened in the last few
frames, and today's pattern. Then it recommends an action. Offline it builds
the assessment from templates; with an LLM it asks for a structured judgement.
"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

from app.alerts.engine import AlertEvent
from app.llm.client import LLMClient
from app.memory.entities import Entity
from app.models import Severity

SYSTEM = """You are a senior security analyst supervising an autonomous drone that patrols a fixed property.
A deterministic rule has raised an alert. Using the entity's history and the recent context,
assess the situation in 1-2 sentences (cite concrete times) and give ONE specific, actionable
recommendation for the on-site guard or operator (who, where, what). Be calm and precise.
If the context suggests a benign explanation, say so and lower confidence."""


class Judgement(BaseModel):
    assessment: str
    recommendation: str
    confidence: float = Field(ge=0, le=1)


def entity_story(e: Optional[Entity]) -> str:
    """Compact history of one entity: visits with times and zones."""
    if e is None:
        return "No tracked entity (telemetry or scene condition)."
    visits = "; ".join(
        f"visit {i + 1}: {v.start:%H:%M}-{v.end:%H:%M} via {', '.join(v.zones)}" for i, v in enumerate(e.visits)
    )
    return f"{e.label} ({e.id}), first seen {e.first_seen:%H:%M}. {visits}."


class Reasoner:
    def __init__(self, llm: LLMClient):
        self.llm = llm

    def review(self, ev: AlertEvent, entity: Optional[Entity], recent: str, digest: str) -> None:
        """Fill alert.assessment and maybe replace the recommendation (in place)."""
        a = ev.alert
        if a.severity < Severity.MEDIUM:
            a.assessment = a.assessment or self._offline(ev, entity)
            return
        if self.llm.enabled:
            prompt = (
                f"ALERT: [{a.severity.name}] {a.title}: {a.message}\n"
                f"Rule's default recommendation: {a.recommendation}\n"
                f"Escalations: {a.escalations or 'none'}\n\n"
                f"ENTITY HISTORY: {entity_story(entity)}\n\n"
                f"LAST FRAMES:\n{recent}\n\nTODAY SO FAR (hourly digest):\n{digest[-2500:]}"
            )
            out = self.llm.json("reasoner.v1", SYSTEM, prompt, Judgement)
            if out:
                a.assessment = out["assessment"]
                a.recommendation = out["recommendation"]
                a.reasoned_by = "llm"
                return
        a.assessment = self._offline(ev, entity)

    @staticmethod
    def _offline(ev: AlertEvent, e: Optional[Entity]) -> str:
        a = ev.alert
        parts = []
        if e is not None and e.type in ("person", "vehicle"):
            n = len(e.visits)
            if n > 1:
                prev = ", ".join(f"{v.start:%H:%M}" for v in e.visits[:-1])
                parts.append(f"{e.label} has visited {n} times (earlier: {prev}).")
            dwell = (e.last_seen - e.visits[-1].start).total_seconds() / 60 if e.visits else 0
            zones = e.visits[-1].zones if e.visits else []
            if dwell >= 1:
                parts.append(f"On site {dwell:.0f} min this visit, seen at {' → '.join(zones)}.")
            if len(e.alert_ids) > 1:
                parts.append(f"This is alert #{len(e.alert_ids)} involving this entity: a pattern, not a one-off.")
        if a.escalations:
            last = a.escalations[-1]
            parts.append(f"Escalated to {Severity(last['to']).name} because the condition persisted ({last['reason']}).")
        return " ".join(parts) or f"Rule '{a.rule_id}' fired at {a.first_ts:%H:%M}."
