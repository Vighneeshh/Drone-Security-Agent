"""FastAPI app: REST + SSE API under /api, and the built React dashboard at /."""
from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.agent.agent import Agent
from app.agent.summary import summarize
from app.agent.tools import AgentTools
from app.config import get_settings
from app.index.semantic import SemanticSearch
from app.index.store import Store
from app.ingest.frames import list_sources
from app.ingest.telemetry import PropertyMap
from app.llm.client import LLMClient
from app.memory.baseline import Baseline
from app.runs import RunManager

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
S = get_settings()
DEFAULT_RUN = "seed-night_intruder"
state: dict[str, Any] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Fresh index on every start: the demo state is fully reproducible from data/.
    for suffix in ("", "-wal", "-shm"):
        p = S.db_path.with_name(S.db_path.name + suffix)
        if p.exists():
            p.unlink()
    store = Store(S.db_path)
    llm = LLMClient(S)
    runs = RunManager(S, store, llm)
    state.update(store=store, llm=llm, runs=runs, pmap=PropertyMap(S.data_dir / "property.yaml"))
    await asyncio.get_running_loop().run_in_executor(None, runs.seed)
    yield


app = FastAPI(title="Drone Security Analyst Agent", version="1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def _store() -> Store:
    return state["store"]


def _runs() -> RunManager:
    return state["runs"]


def _run(run_id: Optional[str]):
    rid = run_id or DEFAULT_RUN
    st = _runs().runs.get(rid)
    if st is None:
        raise HTTPException(404, f"run {rid} not found")
    return st


# ---------------------------------------------------------------- meta
@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "runs": len(_runs().runs)}


@app.get("/api/meta")
def meta() -> dict:
    pm: PropertyMap = state["pmap"]
    llm: LLMClient = state["llm"]
    return {
        "site": {"name": pm.name, "site_id": pm.site_id, "bounds": pm.bounds, "dock": pm.dock,
                 "geofence_buffer": pm.geofence_buffer},
        "zones": [{"id": z.id, "name": z.name, "x_min": z.x_min, "y_min": z.y_min, "x_max": z.x_max,
                   "y_max": z.y_max, "band_m": z.band_m, "default": z.default,
                   "restricted_at_night": z.restricted_at_night} for z in pm.zones],
        "mode": "llm" if llm.enabled else "offline", "provider": S.llm_provider if llm.enabled else None,
        "model": llm.model if llm.enabled else None, "llm_stats": llm.stats,
        "baseline": Baseline.load(S.data_dir / "baseline.json").summary(),
        "default_run": DEFAULT_RUN,
    }


@app.get("/api/sources")
def sources() -> list[dict]:
    return list_sources()


# ---------------------------------------------------------------- runs
class RunRequest(BaseModel):
    source: str = "scenario:night_intruder"
    speed: float = Field(default=2.0, ge=0.25, le=20)


class ControlRequest(BaseModel):
    action: str = Field(pattern="^(pause|resume|speed)$")
    speed: Optional[float] = None


@app.get("/api/runs")
def list_runs() -> list[dict]:
    return [r.public() for r in sorted(_runs().runs.values(), key=lambda r: (not r.id.startswith("seed-"), r.id))]


@app.post("/api/runs")
async def start_run(req: RunRequest) -> dict:
    if req.source not in {s["id"] for s in list_sources()}:
        raise HTTPException(400, f"unknown source {req.source}")
    return _runs().start_replay(req.source, req.speed).public()


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict:
    st = _run(run_id)
    return st.public() | {"stats": _store().stats(run_id)}


@app.post("/api/runs/{run_id}/control")
def control(run_id: str, req: ControlRequest) -> dict:
    _run(run_id)
    return _runs().control(run_id, req.action, req.speed).public()


@app.get("/api/runs/{run_id}/stream")
async def stream(run_id: str, request: Request) -> StreamingResponse:
    _run(run_id)
    q = _runs().subscribe(run_id)

    async def gen():
        try:
            yield f"event: status\ndata: {json.dumps(_run(run_id).public())}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=15)
                    yield msg
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            _runs().unsubscribe(run_id, q)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------------------------------------------------------------- frames / index
class InjectRequest(BaseModel):
    run_id: Optional[str] = None
    description: str = Field(min_length=1, max_length=500)
    zone: Optional[str] = None
    ts: Optional[str] = None
    telemetry: dict[str, Any] = Field(default_factory=dict)


@app.post("/api/frames")
async def inject(req: InjectRequest) -> dict:
    if req.run_id:
        st = _run(req.run_id)
        if st.status in ("running", "paused"):
            raise HTTPException(409, "run is replaying; inject into a completed or live run")
    return await _runs().inject(req.run_id, req.description, req.zone, req.telemetry, req.ts)


@app.get("/api/frames")
def frames(run_id: Optional[str] = None, ts_from: Optional[str] = None, ts_to: Optional[str] = None,
           object: Optional[str] = None, zone: Optional[str] = None, limit: int = 500) -> list[dict]:
    st = _run(run_id)
    return _store().query_frames(st.id, ts_from, ts_to, object, zone, min(limit, 2000))


@app.get("/api/frames/{run_id}/{frame_id}")
def frame(run_id: str, frame_id: int) -> dict:
    f = _store().frame(run_id, frame_id)
    if not f:
        raise HTTPException(404, "frame not found")
    alerts = [a for a in _store().alerts(run_id) if frame_id in a["frame_ids"]]
    return f | {"alerts": alerts}


@app.get("/api/events")
def events(run_id: Optional[str] = None, kind: Optional[str] = None) -> list[dict]:
    return _store().events(_run(run_id).id, kind)


@app.get("/api/alerts")
def alerts(run_id: Optional[str] = None) -> list[dict]:
    return _store().alerts(_run(run_id).id)


@app.post("/api/alerts/{alert_id}/ack")
def ack(alert_id: str, run_id: Optional[str] = None) -> dict:
    st = _run(run_id)
    a = st.pipeline.engine.acknowledge(alert_id)
    if not a:
        raise HTTPException(404, "alert not found")
    _store().upsert_alert(st.id, a.public())
    return a.public()


@app.get("/api/entities")
def entities(run_id: Optional[str] = None) -> list[dict]:
    st = _run(run_id)
    return [e.public() for e in st.pipeline.tracker.tracked()]


@app.get("/api/entities/{entity_id}")
def entity(entity_id: str, run_id: Optional[str] = None) -> dict:
    e = _run(run_id).pipeline.tracker.entities.get(entity_id)
    if not e:
        raise HTTPException(404, "entity not found")
    return e.public(full=True)


@app.get("/api/search")
def search(q: str, run_id: Optional[str] = None, limit: int = 12) -> dict:
    st = _run(run_id)
    return SemanticSearch(_store(), state["pmap"], state["llm"]).search(st.id, q, limit)


# ---------------------------------------------------------------- agent
class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=400)
    run_id: Optional[str] = None


def _summary_for(st) -> dict:
    out = summarize(st.id, _store(), st.pipeline.tracker, st.pipeline.context, state["llm"], st.title)
    if st.meta.get("one_sentence_summary") and st.cursor >= len(st.frames):
        # Real video: the VLM summary written during preprocessing describes the footage itself.
        out = out | {"one_sentence": st.meta["one_sentence_summary"], "mode": "vlm"}
    return out


@app.post("/api/ask")
async def ask(req: AskRequest) -> dict:
    st = _run(req.run_id)
    tools = AgentTools(st.id, _store(), SemanticSearch(_store(), state["pmap"], state["llm"]), st.pipeline.tracker,
                       lambda: _summary_for(st))
    agent = Agent(tools, state["llm"])
    return await asyncio.get_running_loop().run_in_executor(None, agent.ask, req.question)


@app.get("/api/summary")
async def summary(run_id: Optional[str] = None) -> dict:
    st = _run(run_id)
    out = await asyncio.get_running_loop().run_in_executor(None, _summary_for, st)
    hourly = {}
    for f in _store().query_frames(st.id, limit=5000):
        h = f["ts"][11:13]
        b = hourly.setdefault(h, {"hour": h, "frames": 0, "objects": 0, "alerts": 0})
        b["frames"] += 1
        b["objects"] += len(f["detections"])
        b["alerts"] += f["alert_count"]
    order = [f"{(6 + i) % 24:02d}" for i in range(24)]
    out["timeline"] = [hourly.get(h, {"hour": h, "frames": 0, "objects": 0, "alerts": 0}) for h in order]
    out["context"] = st.pipeline.context.snapshot()
    return out


@app.get("/api/eval")
def evaluation() -> dict:
    p = S.data_dir / "eval" / "eval_report.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


@app.get("/api/rules")
def rules() -> dict:
    from app.pipeline import RULES_PATH
    return {"yaml": RULES_PATH.read_text(encoding="utf-8")}


# ---------------------------------------------------------------- static
(S.data_dir / "videos").mkdir(parents=True, exist_ok=True)
app.mount("/media", StaticFiles(directory=S.data_dir / "videos"), name="media")
if S.frontend_dist.exists():
    app.mount("/assets", StaticFiles(directory=S.frontend_dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        f = S.frontend_dist / path
        if path and f.is_file():
            return FileResponse(f)
        return FileResponse(S.frontend_dist / "index.html")
