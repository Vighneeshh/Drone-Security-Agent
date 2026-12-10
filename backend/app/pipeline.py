"""Per-frame orchestration.

ingest -> telemetry->zone -> perceive -> entity memory -> baseline -> rules
-> (reasoner for MEDIUM+) -> context -> index -> result (streamed to the UI)

CLI:  python -m app.pipeline --scenario night_intruder
"""
from __future__ import annotations

import argparse
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from pydantic import ValidationError

from app.alerts.engine import AlertEvent, RuleEngine
from app.alerts.reasoner import Reasoner
from app.config import Settings, get_settings
from app.index.store import Store
from app.ingest.telemetry import PropertyMap, ZoneResolver
from app.llm.client import LLMClient
from app.memory.baseline import Baseline
from app.memory.context import ContextManager
from app.memory.entities import EntityTracker
from app.models import Detection, Frame, FrameResult, Severity, ZoneFix
from app.perception.base import make_label
from app.perception.llm import HybridAnalyzer


RULES_PATH = Path(__file__).parent / "alerts" / "rules.yaml"


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:] if s else s


class Pipeline:
    """Holds ALL state for one run (one drone, one video/day): memory survives across frames."""

    def __init__(self, run_id: str, store: Optional[Store] = None, settings: Optional[Settings] = None,
                 llm: Optional[LLMClient] = None):
        self.s = settings or get_settings()
        self.run_id = run_id
        self.store = store
        self.llm = llm or LLMClient(self.s)
        self.pmap = PropertyMap(self.s.data_dir / "property.yaml")
        self.zones = ZoneResolver(self.pmap)
        self.analyzer = HybridAnalyzer(self.llm, self.s.data_dir / "vocab.json")
        self.tracker = EntityTracker()
        self.baseline = Baseline.load(self.s.data_dir / "baseline.json")
        self.context = ContextManager()
        self.engine = RuleEngine(RULES_PATH, run_id)
        self.reasoner = Reasoner(self.llm)
        self.last_ts: Optional[datetime] = None
        self.last_frame_id = 0
        self.latencies: list[float] = []
        self.raw_triggers = 0

    @property
    def mode(self) -> str:
        return "llm" if self.llm.enabled else "offline"

    # ---- main entry ------------------------------------------------------
    def process(self, raw: dict[str, Any] | Frame) -> FrameResult:
        t0 = time.perf_counter()
        warnings: list[str] = []
        try:
            frame = raw if isinstance(raw, Frame) else Frame.model_validate(raw)
        except ValidationError as e:
            # Malformed input never kills the run: index it as a warning-only frame.
            fid = (raw.get("frame_id") if isinstance(raw, dict) else None) or self.last_frame_id + 1
            ts = self.last_ts or datetime(2026, 12, 9, 6, 0)
            frame = Frame(frame_id=int(fid), ts=ts, description="", telemetry=None)
            warnings.append(f"Malformed frame skipped: {e.errors()[0]['msg']}")
        if not frame.description.strip() and not warnings:
            warnings.append(f"Frame {frame.frame_id} has an empty description; ran telemetry checks only.")
        if self.last_ts and frame.ts < self.last_ts:
            warnings.append(f"Out-of-order timestamp: frame {frame.frame_id} at {frame.ts:%H:%M} arrived after "
                            f"{self.last_ts:%H:%M}; processed with its own timestamp.")
        if frame.telemetry is None:
            warnings.append(f"Telemetry missing for frame {frame.frame_id}.")

        zone = self.zones.resolve(frame.telemetry, frame.ts, frame.description)
        if zone.source == "carried_forward":
            warnings.append(f"Zone carried forward from the previous fix ({zone.zone_name}).")

        # ---- perceive
        if frame.yolo is not None or (isinstance(raw, dict) and raw.get("detections") is not None):
            dets, source = self._vision_detections(raw), "vision"
        else:
            dets, source = self.analyzer.analyze(frame.description) if frame.description.strip() else ([], "offline")

        logs: list[str] = []
        events: list[AlertEvent] = []
        taken: set[str] = set()
        time_s = frame.ts.strftime("%H:%M")

        # ---- remember + judge each detection
        for d in dets:
            upd = self.tracker.observe(d, zone.zone_id, frame.ts, frame.frame_id, taken)
            e = upd.entity
            verdict = self.baseline.check(d.type, zone.zone_id, frame.ts.hour)
            ctx = {
                "ts": frame.ts, "frame_id": frame.frame_id, "object": d.type, "subtype": d.subtype,
                "zone": zone.zone_id, "zone_name": zone.zone_name, "zone_source": zone.source,
                "restricted": bool(getattr(self.pmap.by_id.get(zone.zone_id), "restricted_at_night", False)),
                "confidence": d.confidence, "action": d.action, "text": d.text or frame.description,
                "entity_id": e.id, "label": d.label if d.type == "hazard" else e.label,
                "label_cap": _cap(d.label if d.type == "hazard" else e.label),
                "dwell_min": upd.zone_dwell_min, "visit_count": upd.visit_count_24h, "new_visit": upd.is_new_visit,
                "anomaly": verdict.anomalous, "baseline_expl": verdict.explanation,
                "normal_hours": verdict.normal_hours, "state": d.attributes.get("state"),
                "state_min": upd.state_min, "threat_cue": bool(d.attributes.get("threat_cue")),
            }
            logs.append(self._log_line(d, e.label, zone, time_s, upd))
            new_events = self.engine.evaluate("detection", ctx)
            for ev in new_events:
                if ev.kind == "new" and ev.alert.id not in e.alert_ids:
                    e.alert_ids.append(ev.alert.id)
            events += new_events

        # ---- telemetry / drone safety
        t = frame.telemetry
        tctx = {
            "ts": frame.ts, "frame_id": frame.frame_id, "zone": zone.zone_id, "zone_name": zone.zone_name,
            "zone_source": zone.source.replace("_", " "), "entity_id": None,
            "battery_pct": t.battery_pct if t else None, "wind_mps": t.wind_mps if t else None,
            "alt_m": t.alt_m if t else None, "gps_lost": zone.gps_lost, "geofence_breach": zone.geofence_breach,
        }
        events += self.engine.evaluate("telemetry", tctx)
        self.raw_triggers += len(events)

        # ---- reason about important alerts (new or escalated)
        for ev in events:
            if ev.kind in ("new", "escalated"):
                ent = self.tracker.entities.get(ev.alert.entity_id or "")
                self.reasoner.review(ev, ent, self.context.recent(), self.context.day_digest())
                self.context.add_alert(frame.ts, f"{ev.alert.severity.name} {ev.alert.title} ({time_s})")

        self.context.add_frame(frame.ts, zone.zone_name, [self.tracker.entities[d.entity_id].label
                                                          for d in dets if d.entity_id], logs)
        new = [ev.alert.public() for ev in events if ev.kind == "new"]
        seen_new = {a["id"] for a in new}
        updated = list({ev.alert.id: ev.alert.public() for ev in events
                        if ev.kind != "new" and ev.alert.id not in seen_new}.values())
        for ev in events:
            if ev.kind == "escalated":
                logs.append(f"⚠ {ev.alert.title} escalated to {ev.alert.severity.name}: {ev.alert.message}")

        if self.last_ts is None or frame.ts > self.last_ts:
            self.last_ts = frame.ts
        self.last_frame_id = max(self.last_frame_id, frame.frame_id)
        latency = (time.perf_counter() - t0) * 1000
        self.latencies.append(latency)
        result = FrameResult(
            run_id=self.run_id, frame_id=frame.frame_id, ts=frame.ts, description=frame.description,
            telemetry=frame.telemetry, zone=zone, detections=dets, logs=logs, new_alerts=new,
            updated_alerts=updated, perception_source=source, thumbnail=frame.thumbnail, warnings=warnings,
            latency_ms=round(latency, 2),
        )
        if self.store:
            self.store.add_frame(self.run_id, result.model_dump(mode="json"))
            if dets:
                self.store.upsert_entities(self.run_id, [self.tracker.entities[d.entity_id].public()
                                                         for d in dets if d.entity_id])
        return result

    # ---- helpers ---------------------------------------------------------
    @staticmethod
    def _log_line(d: Detection, label: str, zone: ZoneFix, time_s: str, upd) -> str:
        if d.type == "gate":
            st = d.attributes.get("state", "?")
            extra = f" for {upd.state_min:.0f} min" if st == "open" and upd.state_min >= 1 else ""
            return f"{zone.zone_name} {st}{extra}, {time_s}."
        if d.type == "hazard":
            return f"{_cap(d.label)} detected at {zone.zone_name}, {time_s}."
        verb = d.action or "spotted"
        line = f"{_cap(label)} {verb} at {zone.zone_name}, {time_s}."
        if upd.is_new_visit and upd.visit_count_24h > 1:
            line += f" (visit #{upd.visit_count_24h} in 24 h)"
        if d.confidence < 0.6:
            line += " (low confidence)"
        return line

    def _vision_detections(self, raw: dict[str, Any]) -> list[Detection]:
        """Real-video frames already carry VLM detections from preprocessing."""
        out = []
        for d in raw.get("detections") or []:
            det = Detection(type=d.get("type", "object"), subtype=d.get("subtype"),
                            attributes={k: str(v) for k, v in (d.get("attributes") or {}).items() if v},
                            action=d.get("action"), confidence=float(d.get("confidence", 0.8)),
                            text=raw.get("description", ""))
            det.label = make_label(det)
            out.append(det)
        return out

    def finish(self) -> None:
        """Persist final entity state (all entities, not only the ones touched last)."""
        if self.store:
            self.store.upsert_entities(self.run_id, [e.public() for e in self.tracker.tracked()])


def main() -> None:
    from app.ingest.frames import load_source

    ap = argparse.ArgumentParser(description="Replay a scenario through the agent and print logs + alerts.")
    ap.add_argument("--scenario", default="night_intruder")
    ap.add_argument("--quiet", action="store_true", help="only print alerts")
    args = ap.parse_args()
    _, frames = load_source(f"scenario:{args.scenario}")
    p = Pipeline("cli", store=Store(":memory:"))
    print(f"mode={p.mode} frames={len(frames)}")
    for f in frames:
        r = p.process(f)
        if not args.quiet:
            for line in r.logs:
                print(f"  LOG   {line}")
            for w in r.warnings:
                print(f"  WARN  {w}")
        for a in r.new_alerts:
            print(f"  ALERT [{a['severity']:8s}] {a['message']}")
        for a in r.updated_alerts:
            if a["escalations"] and a["escalations"][-1]["ts"] == r.ts.isoformat():
                print(f"  ESCAL [{a['severity']:8s}] {a['message']}")
    print("\nEntities:")
    for e in p.tracker.tracked():
        if e.type in ("person", "vehicle"):
            print(f"  {e.id:7s} {e.label:35s} visits={len(e.visits)} sightings={len(e.sightings)}")
    print(f"\n{len(p.engine.alerts)} alerts, {p.engine.suppressed} duplicate triggers absorbed, "
          f"avg latency {sum(p.latencies) / len(p.latencies):.2f} ms/frame")


if __name__ == "__main__":
    main()
