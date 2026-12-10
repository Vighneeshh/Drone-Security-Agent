"""Run manager: seeded runs, live replays, live frame injection, SSE fan-out.

Each run owns one Pipeline (and so its own memory). Replays are asyncio tasks
that push FrameResults to every SSE subscriber. Pipeline.process runs in a
worker thread so a slow LLM call never blocks the event loop. Runs are
independent, so several evaluators can replay at once without interfering.
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Optional

from app.config import Settings
from app.index.store import Store
from app.ingest.frames import list_sources, load_source
from app.llm.client import LLMClient
from app.pipeline import Pipeline

log = logging.getLogger("runs")


@dataclass
class RunState:
    id: str
    source: str
    title: str
    pipeline: Pipeline
    frames: list[dict[str, Any]]
    cursor: int = 0
    status: str = "running"          # running | paused | completed | live
    speed: float = 1.0
    task: Optional[asyncio.Task] = None
    resume: asyncio.Event = field(default_factory=asyncio.Event)
    subscribers: set[asyncio.Queue] = field(default_factory=set)
    meta: dict[str, Any] = field(default_factory=dict)

    def public(self) -> dict[str, Any]:
        return {"id": self.id, "source": self.source, "title": self.title, "status": self.status,
                "speed": self.speed, "frames_total": len(self.frames), "frames_done": self.cursor,
                "mode": self.pipeline.mode, "kind": self.source.split(":")[0],
                "description": self.meta.get("description", "")}


class RunManager:
    MAX_RUNS = 40

    def __init__(self, settings: Settings, store: Store, llm: LLMClient):
        self.s, self.store, self.llm = settings, store, llm
        self.runs: dict[str, RunState] = {}

    # ---- creation ----------------------------------------------------------
    def _new(self, source: str, run_id: Optional[str] = None) -> RunState:
        meta, frames = load_source(source) if source != "live" else ({"title": "Live injection"}, [])
        run_id = run_id or f"run-{uuid.uuid4().hex[:6]}"
        p = Pipeline(run_id, store=self.store, settings=self.s, llm=self.llm)
        title = meta.get("title", source)
        self.store.create_run(run_id, source, source.split(":")[0], title, p.mode, len(frames),
                              {"description": meta.get("description", "")})
        st = RunState(id=run_id, source=source, title=title, pipeline=p, frames=frames, meta=meta)
        st.resume.set()
        self.runs[run_id] = st
        self._evict()
        return st

    def _evict(self) -> None:
        """Bound memory: drop the oldest finished non-seed runs."""
        extra = [r for r in self.runs.values() if not r.id.startswith("seed-") and r.status == "completed"]
        while len(self.runs) > self.MAX_RUNS and extra:
            self.runs.pop(extra.pop(0).id, None)

    def seed(self) -> None:
        """Process every source instantly so the dashboard is never empty on first open."""
        for src in list_sources():
            rid = f"seed-{src['name']}"
            if rid in self.runs:
                continue
            st = self._new(src["id"], rid)
            for f in st.frames:
                st.pipeline.process(f)
            st.cursor = len(st.frames)
            st.status = "completed"
            st.pipeline.finish()
            self.store.update_run(rid, status="completed")
            log.info("seeded %s (%d frames, %d alerts)", rid, len(st.frames), len(st.pipeline.engine.alerts))

    # ---- live replay -------------------------------------------------------
    def start_replay(self, source: str, speed: float = 1.0) -> RunState:
        st = self._new(source)
        st.speed = max(0.25, min(speed, 20.0))
        st.task = asyncio.create_task(self._replay(st))
        return st

    async def _replay(self, st: RunState) -> None:
        loop = asyncio.get_running_loop()
        try:
            while st.cursor < len(st.frames):
                await st.resume.wait()
                raw = st.frames[st.cursor]
                result = await loop.run_in_executor(None, st.pipeline.process, raw)
                st.cursor += 1
                await self._broadcast(st, "frame", result.model_dump(mode="json"))
                await asyncio.sleep(self.s.replay_base_interval_s / st.speed)
            st.status = "completed"
            st.pipeline.finish()
            self.store.update_run(st.id, status="completed")
            await self._broadcast(st, "status", st.public())
        except asyncio.CancelledError:
            raise
        except Exception as e:  # never let one bad frame kill the server
            log.exception("replay %s failed", st.id)
            st.status = "completed"
            await self._broadcast(st, "error", {"message": str(e)})

    def control(self, run_id: str, action: str, speed: Optional[float] = None) -> RunState:
        st = self.runs[run_id]
        if action == "pause" and st.status == "running":
            st.resume.clear()
            st.status = "paused"
        elif action == "resume" and st.status == "paused":
            st.resume.set()
            st.status = "running"
        if speed:
            st.speed = max(0.25, min(speed, 20.0))
        self.store.update_run(run_id, status=st.status)
        return st

    # ---- live injection ----------------------------------------------------
    async def inject(self, run_id: Optional[str], description: str, zone: Optional[str], telemetry: dict,
                     ts: Optional[str]) -> dict[str, Any]:
        st = self.runs.get(run_id or "") if run_id else None
        if st is None:
            st = next((r for r in self.runs.values() if r.source == "live"), None) or self._new("live", "live")
            st.status = "live"
        p = st.pipeline
        tel = dict(telemetry or {})
        if zone and not ({"lat", "lon"} <= tel.keys()):
            tel = p.pmap.pose_for_zone(zone, alt_m=float(tel.get("alt_m") or 40)) | {
                k: v for k, v in tel.items() if k not in ("lat", "lon", "heading")}
        tel.setdefault("battery_pct", 80)
        tel.setdefault("wind_mps", 3.0)
        when = ts or ((p.last_ts + timedelta(minutes=1)).isoformat() if p.last_ts
                      else datetime.now().replace(second=0, microsecond=0).isoformat())
        raw = {"frame_id": p.last_frame_id + 1, "ts": when, "description": description, "telemetry": tel}
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(None, p.process, raw)
        p.finish()
        st.frames.append(raw)
        st.cursor = len(st.frames)
        payload = result.model_dump(mode="json")
        await self._broadcast(st, "frame", payload)
        return payload | {"run_id": st.id}

    # ---- SSE ---------------------------------------------------------------
    def subscribe(self, run_id: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        self.runs[run_id].subscribers.add(q)
        return q

    def unsubscribe(self, run_id: str, q: asyncio.Queue) -> None:
        if run_id in self.runs:
            self.runs[run_id].subscribers.discard(q)

    async def _broadcast(self, st: RunState, event: str, data: Any) -> None:
        msg = f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"
        for q in list(st.subscribers):
            if q.full():
                continue  # slow client: drop rather than block the replay
            q.put_nowait(msg)
