# Prompts (process log)

## 0. Before prompting
Read the PDF twice. Noted that **evaluators do not read code**: they open the link, read the report and watch the
video. So the plan optimised for a demo that never breaks, visible reasoning across the whole video, and a
report with real experiments. Split of weights: correctness 25, reasoning/scale 25, innovation 30, docs 20.

## 1. First prompt (build brief)
I wrote a structured brief ("Build Prompt: Drone Security Analyst Agent") covering: the core idea (telemetry →
zone fusion, entity memory, two-layer rules + reasoning, baseline learning, alert hygiene, safety alerts), the tech
stack with reasons, a hard "must work with no API key" requirement, the data plan (5 scenarios with ground truth +
one real clip), the module layout, API, dashboard panels, test suites, scalability notes, phases with stop points,
and rules for the assistant (decision log, AI usage log, "tell me if something is over-scoped").

*(Paste the full prompt text here, or show it in the video.)*

## 2. Asked for a plan first
"First let me know the plan." Claude mapped the brief to the grading table and flagged gaps (no time set aside for
the report/video, no feature spec). It proposed cuts (Chroma → SQLite FTS5, Render → HF Spaces, deploy early,
YOLO optional, fewer checkpoints) and a schedule to be deployed by 11 Dec afternoon.

## 3. "Implement your plan … complete and deployed by tomorrow afternoon"
Built in order: scaffold → core pipeline (CLI) → tests + eval → LLM layer → API/SSE → dashboard → video
preprocessing → Docker/docs. Course corrections during the build are in DECISIONS.md (5–11).

## 4. Next prompts
*(Add any later prompts here: e.g. LLM-mode evaluation, real clip, deployment, report drafting.)*
