# AI usage log

Tool: **Claude Code** (Claude Opus 5.5) in the Claude desktop app, pair-programming from a build prompt I wrote
(see PROMPTS.md).

| Part | Who | Notes |
|---|---|---|
| Plan, scope cuts, schedule | Me + Claude | I wrote the build prompt; Claude critiqued it against the PDF's grading weights and proposed cuts (Chroma → FTS5, Render → HF Spaces, deploy early, YOLO optional). I approved the plan. |
| Property map, scenario design | Claude drafted, I reviewed | Incidents, timings and ground truth per scenario. |
| `rules.yaml` (the AI-generated component) | Claude drafted | Then tuned against evaluation results: main gate made non-restricted, threat_cue added. |
| Offline parser, entity memory, baseline, rule engine, index, agent, API, dashboard | Claude wrote | Iterated with tests; bugs found by the eval harness were fixed (see DECISIONS 5–8). |
| Held-out scenario | Claude wrote, after rules were frozen | Ground truth fixed before the first run; parser deliberately not tuned on it. |
| Tests (54) + eval harness | Claude wrote | All green; numbers in data/eval. |
| Report and video narration | Me | Using DECISIONS.md, the eval tab and this log. |

## What I checked and changed myself
*(Fill in honestly before submitting: e.g. which recommendations you reworded, which thresholds you changed,
anything you rejected.)*

## Where the AI got it wrong (and how we caught it)
* Baseline flagged a truck at 14:25 → caught by running the scenario CLI; switched to an activity envelope.
* Re-identification merged a hatchback into a Civic → caught by eye on the CLI entity list; added body style.
* A visit-gap rule split one parked car into two visits → caught by reasoning about patrol cadence.
* Parser read "car door handles" as a vehicle and "parking lot" as an action → caught by a dump of all parses.
* Offline F1 = 1.0 looked too good → added a held-out paraphrase scenario; offline F1 there is 0.56.
* Planned model `gemini-2.5-flash` returned 404 for a new key, and `gemini-3.5-flash` hit the 20-requests/day free
  quota → caught when the video preprocessing logged errors; listed the models the key can use, moved to
  flash-lite and committed the LLM cache (DECISIONS 16).
