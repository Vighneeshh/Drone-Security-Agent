"""Layer-1 rule engine: declarative YAML rules -> alerts, with hygiene.

Hygiene features:
  * dedup     - triggers sharing a dedup key (rule + entity/zone) update one alert
  * cooldown  - an alert stays "open" while re-triggered within cooldown_min
  * escalation- while the condition persists, severity climbs the escalate[] ladder
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

import yaml

from app.models import Alert, Severity


class _SafeDict(dict):
    def __missing__(self, key: str) -> str:
        return "?"


def _fmt(template: str, ctx: dict[str, Any]) -> str:
    vals = _SafeDict({k: (v if v is not None else "?") for k, v in ctx.items()})
    try:
        return template.format_map(vals)
    except (ValueError, TypeError):  # a numeric format applied to "?"
        return template


def _hhmm(s: str) -> int:
    h, m = map(int, s.split(":"))
    return h * 60 + m


def in_window(ts: datetime, window: list[str]) -> bool:
    """True if ts's clock time is inside [start, end); windows may wrap midnight."""
    t = ts.hour * 60 + ts.minute
    a, b = _hhmm(window[0]), _hhmm(window[1])
    return a <= t < b if a <= b else (t >= a or t < b)


def matches(cond: dict[str, Any], ctx: dict[str, Any]) -> bool:
    """Evaluate one condition set against a context dict (all keys must hold)."""
    for key, want in cond.items():
        if key == "hours":
            if not in_window(ctx["ts"], want):
                return False
            continue
        if key == "keywords_any":
            text = (ctx.get("text") or "").lower()
            if not any(k in text for k in want):
                return False
            continue
        if key == "any_of":
            if not any(matches(c, ctx) for c in want):
                return False
            continue
        for suffix, op in (("_not_in", lambda a, b: a not in b), ("_in", lambda a, b: a in b),
                           ("_gte", lambda a, b: a >= b), ("_lte", lambda a, b: a <= b),
                           ("_gt", lambda a, b: a > b), ("_lt", lambda a, b: a < b)):
            if key.endswith(suffix):
                field_ = key[: -len(suffix)]
                have = ctx.get(field_)
                if have is None or not op(have, want):
                    return False
                break
        else:
            if ctx.get(key) != want:
                return False
    return True


@dataclass
class Rule:
    id: str
    category: str
    scope: str
    title: str
    when: dict[str, Any]
    severity: Severity
    message: str
    recommendation: str = ""
    escalate: list[dict[str, Any]] = field(default_factory=list)
    dedup_by: str = "entity"
    cooldown_min: float = 15

    def stage(self, ctx: dict[str, Any]) -> tuple[Severity, str]:
        """Highest severity whose condition currently holds, and why."""
        sev, why = self.severity, "initial"
        for e in self.escalate:
            s = Severity.parse(e["severity"])
            if s > sev and matches(e["when"], ctx):
                sev, why = s, ", ".join(f"{k}={v}" for k, v in e["when"].items())
        return sev, why


@dataclass
class AlertEvent:
    kind: str          # "new" | "escalated" | "updated"
    alert: Alert
    rule: Rule


class RuleEngine:
    def __init__(self, rules_path: Path, run_id: str = "cli"):
        cfg = yaml.safe_load(rules_path.read_text(encoding="utf-8"))
        self.rules = [
            Rule(id=r["id"], category=r["category"], scope=r["scope"], title=r["title"], when=r["when"],
                 severity=Severity.parse(r["severity"]), message=r["message"],
                 recommendation=r.get("recommendation", ""), escalate=r.get("escalate", []),
                 dedup_by=r.get("dedup_by", "entity"), cooldown_min=r.get("cooldown_min", 15))
            for r in cfg["rules"]
        ]
        self.run_id = run_id
        self.open: dict[str, Alert] = {}   # dedup key -> most recent alert
        self.alerts: list[Alert] = []
        self.suppressed = 0                # re-triggers absorbed by dedup (for metrics)

    def _key(self, rule: Rule, ctx: dict[str, Any]) -> str:
        part = {"entity": ctx.get("entity_id"), "zone": ctx.get("zone"),
                "entity_zone": f"{ctx.get('entity_id')}@{ctx.get('zone')}", "global": "*"}[rule.dedup_by]
        return f"{rule.id}:{part}"

    def evaluate(self, scope: str, ctx: dict[str, Any]) -> list[AlertEvent]:
        """Run every rule of the given scope against ctx; return alert changes."""
        events: list[AlertEvent] = []
        ts: datetime = ctx["ts"]
        for rule in self.rules:
            if rule.scope != scope or not matches(rule.when, ctx):
                continue
            sev, why = rule.stage(ctx)
            key = self._key(rule, ctx)
            cur: Optional[Alert] = self.open.get(key)
            fctx = ctx | {"time": ts.strftime("%H:%M")}
            if cur and abs(ts - cur.last_ts) <= timedelta(minutes=rule.cooldown_min):
                cur.last_ts = max(cur.last_ts, ts)
                cur.count += 1
                if ctx.get("frame_id") not in cur.frame_ids:
                    cur.frame_ids.append(ctx.get("frame_id"))
                if sev > cur.severity:
                    cur.escalations.append({"ts": ts.isoformat(), "from": int(cur.severity), "to": int(sev),
                                            "reason": why, "frame_id": ctx.get("frame_id")})
                    cur.severity = sev
                    cur.message = _fmt(rule.message, fctx)
                    events.append(AlertEvent("escalated", cur, rule))
                else:
                    self.suppressed += 1
                    events.append(AlertEvent("updated", cur, rule))
                continue
            alert = Alert(
                id=f"al-{uuid.uuid4().hex[:8]}", run_id=self.run_id, rule_id=rule.id,
                category=rule.category, severity=sev, title=rule.title, message=_fmt(rule.message, fctx),
                zone_id=ctx.get("zone"),
                entity_id=ctx.get("entity_id"), first_ts=ts, last_ts=ts, frame_ids=[ctx.get("frame_id")],
                recommendation=_fmt(rule.recommendation, fctx),
            )
            if sev > rule.severity:
                alert.escalations.append({"ts": ts.isoformat(), "from": int(rule.severity), "to": int(sev),
                                          "reason": f"raised directly ({why})", "frame_id": ctx.get("frame_id")})
            self.open[key] = alert
            self.alerts.append(alert)
            events.append(AlertEvent("new", alert, rule))
        return events

    def acknowledge(self, alert_id: str) -> Optional[Alert]:
        for a in self.alerts:
            if a.id == alert_id:
                a.status = "acknowledged"
                return a
        return None
