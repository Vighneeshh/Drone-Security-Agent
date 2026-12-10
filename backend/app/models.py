"""Typed data contracts shared by every pipeline stage and the API."""
from __future__ import annotations

from datetime import datetime
from enum import IntEnum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class Severity(IntEnum):
    """Ordered so severities can be compared (HIGH > MEDIUM)."""

    INFO = 0
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4

    @classmethod
    def parse(cls, value: str | int | "Severity") -> "Severity":
        if isinstance(value, Severity):
            return value
        if isinstance(value, int):
            return cls(value)
        return cls[value.upper()]


class Telemetry(BaseModel):
    """One telemetry tick from the drone. Any field may be missing in the wild."""

    lat: Optional[float] = None
    lon: Optional[float] = None
    alt_m: Optional[float] = None
    heading: Optional[float] = None
    battery_pct: Optional[float] = None
    wind_mps: Optional[float] = None
    gps_fix: bool = True


class Frame(BaseModel):
    """Raw input: a timestamped frame description plus the telemetry at that moment."""

    frame_id: int
    ts: datetime
    description: str
    telemetry: Optional[Telemetry] = None
    thumbnail: Optional[str] = None          # real-video mode: path to a JPEG
    yolo: Optional[list[dict[str, Any]]] = None  # real-video mode: raw detector output


class ZoneFix(BaseModel):
    """Result of fusing telemetry with the property map."""

    zone_id: str
    zone_name: str
    source: Literal["telemetry", "carried_forward", "text_hint", "unknown"]
    x: Optional[float] = None
    y: Optional[float] = None
    view_x: Optional[float] = None
    view_y: Optional[float] = None
    geofence_breach: bool = False
    gps_lost: bool = False


class Detection(BaseModel):
    """One thing perceived in a frame."""

    type: Literal["person", "vehicle", "animal", "hazard", "gate", "object"]
    subtype: Optional[str] = None
    attributes: dict[str, str] = Field(default_factory=dict)
    action: Optional[str] = None
    confidence: float = 0.9
    text: str = ""                 # the clause this detection came from
    entity_id: Optional[str] = None
    label: str = ""                # human label, e.g. "blue Ford F150 truck"


class Alert(BaseModel):
    """A raised alert, with its escalation history."""

    id: str
    run_id: str
    rule_id: str
    category: Literal["security", "safety", "ai"]
    severity: Severity
    title: str
    message: str
    zone_id: Optional[str] = None
    entity_id: Optional[str] = None
    first_ts: datetime
    last_ts: datetime
    frame_ids: list[int] = Field(default_factory=list)
    count: int = 1
    escalations: list[dict[str, Any]] = Field(default_factory=list)
    recommendation: str = ""
    assessment: str = ""
    reasoned_by: Literal["rules", "llm"] = "rules"
    status: Literal["open", "acknowledged"] = "open"

    def public(self) -> dict[str, Any]:
        d = self.model_dump(mode="json")
        d["severity"] = self.severity.name
        for e in d["escalations"]:
            for k in ("from", "to"):
                if isinstance(e.get(k), int):
                    e[k] = Severity(e[k]).name
        return d


class FrameResult(BaseModel):
    """Everything the pipeline produced for one frame; streamed to the UI."""

    run_id: str
    frame_id: int
    ts: datetime
    description: str
    telemetry: Optional[Telemetry]
    zone: ZoneFix
    detections: list[Detection]
    logs: list[str]
    new_alerts: list[dict[str, Any]]
    updated_alerts: list[dict[str, Any]]
    perception_source: Literal["offline", "llm", "cache", "vision"] = "offline"
    thumbnail: Optional[str] = None
    warnings: list[str] = Field(default_factory=list)
    latency_ms: float = 0.0
