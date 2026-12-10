# Decision log

Each entry: decision, alternatives, why. These are the choices I expect to be asked about.

1. **SQLite FTS5 + optional embedding rerank instead of ChromaDB + sentence-transformers.**
   Alternatives: ChromaDB with local MiniLM; pgvector. sentence-transformers pulls in PyTorch (~2 GB image) and
   runs out of memory on free hosts. Retrieval here is mostly *structured* ("garage", "night", "truck"), so
   query understanding → SQL filters, then BM25, then Gemini-embedding rerank, covers the need with zero extra
   infrastructure. Path to pgvector/Qdrant is in ARCHITECTURE.md.

2. **Render (free, Docker) for hosting.** The first choice was Hugging Face Spaces (Docker), but Docker Spaces now
   require a paid plan. Render's free tier builds the same Dockerfile from GitHub. Its catch is sleeping after 15 min
   idle (≈50 s cold start), solved with an uptime monitor pinging `/api/health`. 512 MB RAM is enough because we
   deliberately avoided PyTorch (decision 1).

3. **Plain `sqlite3` instead of SQLAlchemy.** The schema is 7 tables and FTS5 needs raw SQL anyway. Fewer moving parts.

4. **Zone comes from telemetry, not text.** The drone moves, so the camera footprint (projected forward by
   altitude and gimbal pitch) decides the zone. The text is used only as a last-resort hint when GPS is gone.
   Tested by the generator, which never writes the zone into telemetry and keeps a hidden ground truth.

5. **Main gate is not "restricted at night".** It's the public-facing entrance. A person *at* the gate is handled by
   loitering + baseline rules; restricted-zone alerts are for garage, generator, roof and inside the perimeter fence.
   (The first version marked it restricted and produced a redundant alert on every intruder frame.)

6. **Baseline = activity envelope, not raw hourly rate.** The first version (smoothed hourly rate) flagged a truck at
   14:25 because the week of history happened to have no vehicles in that exact hour. Sparse history needs a
   coarser model. Inside the learned envelope counts as normal; outside it, rarity decides. Frozen during a run.

7. **Body style is a re-identification attribute.** Caught by the evaluation: a "grey hatchback" at 22:40 was
   merged with the grey Honda Civic (same colour, both "car"). Adding body style (sedan / hatchback / pickup /
   SUV) fixed it without over-splitting partial descriptions ("blue pickup truck" still matches the F150).

8. **Visits end on "leaving" or after 6 h of silence, not after 90 minutes.** Parked cars aren't re-seen on every
   patrol; a 90-minute gap rule counted the morning Corolla as two visits.

9. **Hybrid perception: LLM only on hard frames.** Calling the LLM on every frame costs money, is slow and hits
   free-tier rate limits. A frame is "hard" if it has vocabulary the parser has never seen, hedging, groups, or
   text with no detection. Result: ~6% of frames go to the LLM, and every held-out incident frame is among them.

10. **Held-out scenario, written after the rules were frozen.** On the 5 development scenarios offline F1 = 1.0,
    which mostly shows I tuned the rules on them. `holdout_paraphrase` describes the same kinds of incidents in
    new words ("barrier left up", "ute", "scaling the fence"). Ground truth was written before running it. Offline
    F1 there is 0.56; I did **not** tune the parser on it. It measures what the LLM layer adds.

11. **LLM `threat_cue` feeds the rules instead of the LLM raising alerts directly.** The rule
    `suspicious_behaviour` fires on keywords *or* on an LLM-extracted threat cue. Alerts stay deterministic and
    auditable (dedup, cooldown and severity still come from YAML), while the LLM supplies judgement the
    keywords can't.

12. **ReAct with structured JSON output instead of vendor function calling.** Each step returns
    `{action: tool|final, tool, args_json, answer, cited_frame_ids}`. It works the same on Gemini, OpenAI or Groq,
    validates with Pydantic, is cacheable, and is capped at 4 tool calls.

13. **Severity semantics.** An alert starts at the highest stage whose condition already holds (battery 15% straight
    away is CRITICAL), and the escalation history records it. Re-triggers inside the cooldown update the same
    alert (count++); after the cooldown a new incident starts.

14. **The index is rebuilt on every start.** The deployed demo is reproducible from `data/`, needs no database
    migrations, and every evaluator sees the same state. Live replays and injections are per-run and isolated.

15. **Real video is preprocessed offline.** No GPU on the server and VLM rate limits. Change detection (+ optional
    YOLO) gates the VLM; the app replays the cached JSONL. Telemetry for the clip is simulated and labelled as such.
