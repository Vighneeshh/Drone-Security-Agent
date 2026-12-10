---
title: Drone Security Analyst Agent
emoji: 🛰️
colorFrom: blue
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
---

# Drone Security Analyst Agent

A docked drone patrols a fixed property. This agent takes in **telemetry plus video frames**, works out
**where the camera is looking** from the telemetry, **remembers every entity across the whole day**, learns
what is **normal** for the site, raises **security and safety alerts** (deduplicated, with cooldowns and
escalation), **indexes every frame**, and **answers follow-up questions** with cited frames.

**Live demo:** `https://<your-space>.hf.space` *(fill in after deploying)*

| What the brief asks | Where to see it in the app |
|---|---|
| Process simulated telemetry + frames | *Replay live* (header) streams any day frame by frame over SSE |
| Identify objects/events, log with context | *Operations → Event log* ("Blue Ford F150 truck parked at Garage, 13:44. (visit #2 in 24 h)") |
| Security & safety alerts from rules | *Alerts* panel: severity, escalation history, assessment, recommendation, acknowledge |
| Frame-by-frame index, query by time/object | *Frame Index*: time range, object and zone filters, semantic search |
| Tests | `backend/tests` (54 tests) + *Evaluation* tab (precision/recall/F1 vs ground truth) |
| Dashboard / video summary / follow-up Q&A | The whole app; *Summary card*; *Ask the Agent* |

## Run locally

```bash
python -m venv .venv && .venv/Scripts/activate      # Windows; use bin/activate on macOS/Linux
pip install -r backend/requirements-dev.txt
cd frontend && npm install && npm run build && cd ..
cp .env.example .env                                  # optional: add GEMINI_API_KEY for LLM mode
uvicorn app.main:app --app-dir backend --port 8000    # open http://localhost:8000
```

CLI (no UI): `cd backend && python -m app.pipeline --scenario night_intruder`
Tests: `cd backend && pytest -q` · Evaluation: `cd backend && python scripts/run_eval.py --mode both`

### Regenerating data
```bash
cd backend
python scripts/generate_scenarios.py   # 6 scenario days + 7 normal "history" days
python scripts/build_baseline.py       # learn the normal pattern + parser vocabulary
python scripts/run_eval.py             # writes data/eval/eval_report*.json (shown in the app)
```

## Modes
* **Offline (no API key):** regex/attribute perception, template reasoning, keyword-routed Q&A, BM25 search.
  Fully functional; the demo can never break because of quota or network problems.
* **LLM (`GEMINI_API_KEY` set):** the LLM handles *hard* frames only (~6% of frames), reviews MEDIUM+ alerts with
  entity history and context, writes summaries, runs the ReAct Q&A agent, and reranks search with embeddings.
  Every call is schema-validated, has a timeout and retries, is disk-cached, sits behind a circuit breaker
  and falls back to offline. `LLM_PROVIDER=openai_compat` switches to OpenAI or Groq.

## Real video (bonus)
`backend/scripts/preprocess_video.py` samples a real aerial clip, runs change detection (plus optional YOLO), and
calls the Gemini VLM **only on scene changes**. It writes `data/videos/<name>/frames.jsonl` + thumbnails, which
the app replays like a scenario (pick the 🎥 run). The clip has no telemetry, so a patrol over chosen zones is
simulated; that is stated in the run description.

Clips used in the demo (Pexels License, free to use; the .mp4 files are not committed, only the processed output):
* *Aerial footage of a parking lot*: https://www.pexels.com/video/aerial-footage-of-a-parking-lot-5587732/
  (2 fps, 57 frames, VLM on 8 = 86% fewer calls)
* *Drone footage of people walking in a street*: https://www.pexels.com/video/drone-footage-of-people-walking-in-a-street-4765988/
  (2 fps, 37 frames, VLM on 21 = 43% fewer calls: the camera moves, see DECISIONS 17)

Where to get a clip: any short public aerial/drone clip of a car park or gate with people and vehicles,
e.g. free-licence drone footage from Pexels/Pixabay (check the licence), or a VisDrone sequence (research use).
```bash
pip install -r backend/requirements-video.txt
python backend/scripts/preprocess_video.py --video clip.mp4 --name parking_patrol \
  --title "Aerial patrol: parking lot" --source-url <url> --license "<licence>" --fps 1 --max-frames 90
```
Why offline: VLM calls are slow and rate-limited, and the server has no GPU. Preprocessing once means every
visitor sees the same rich captions instantly and for free. The trade-off is that it is not live; in production
the same cascade would run on the dock (edge) with the VLM in the cloud (see ARCHITECTURE.md).

## Deploy (Render, free, Docker)
1. Push this repo to GitHub.
2. On render.com: **New → Blueprint** → pick the repo (uses `render.yaml`), or **New → Web Service** → Docker.
3. Set the `GEMINI_API_KEY` environment variable in the Render dashboard (optional: without it the app runs offline).
4. Free instances sleep after 15 min idle. Point a free uptime monitor (UptimeRobot, cron-job.org) at
   `https://<service>.onrender.com/api/health` every 10 min so evaluators never hit a cold start.

The Dockerfile builds the React app, then serves it plus the API from one container (`$PORT`).
The index is rebuilt from `data/` on every start, so the demo is reproducible.
(Hugging Face Docker Spaces now need a paid plan, so they were dropped; see DECISIONS.md.)

Environment variables: `GEMINI_API_KEY`, `GEMINI_MODEL` (default `gemini-3.5-flash-lite`), `LLM_PROVIDER`,
`OPENAI_API_KEY`/`OPENAI_BASE_URL`/`OPENAI_MODEL`, `FORCE_OFFLINE`, `DB_PATH`.

## Docs
[ARCHITECTURE.md](ARCHITECTURE.md) · [DECISIONS.md](DECISIONS.md) · [AI_USAGE.md](AI_USAGE.md) · [PROMPTS.md](PROMPTS.md)
