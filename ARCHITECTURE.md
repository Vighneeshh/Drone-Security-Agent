# Architecture

## Per-frame pipeline

```
 frame text / VLM caption ─┐
                           ├─► ingest ─► telemetry→zone ─► perception ─► entity memory ─► baseline
 telemetry tick ───────────┘   (validate,  (GPS→metres→     (offline      (re-id, visits,   (learned
                               flag bad)   camera footprint  parser; LLM   dwell, timeline)  hour envelope)
                                           →zone polygon)    on hard
                                                             frames)
        ┌───────────────────────────────────────────────────────────────────────────────┘
        ▼
  rule engine (L1, YAML) ─► reasoner (L2, MEDIUM+) ─► context (rolling window + hourly digests)
  dedup · cooldown ·         entity history + recent      │
  escalation                 frames → assessment +        ▼
                             recommendation          index: SQLite (frames, frame_objects, events,
                                                     alerts, entities) + FTS5 ─► SSE to dashboard
                                                                                  Q&A agent (6 tools)
```

All state for one drone/day lives in a `Pipeline` object (`backend/app/pipeline.py`). Memory therefore persists
across the whole video, and two replays never share state.

### Telemetry → zone fusion
`ingest/telemetry.py` projects lat/lon into local metres around the site origin. It then moves forward along the
heading by `alt / tan(gimbal pitch)` (the camera looks ahead and down, not straight below) and looks the ground
point up in the zone map (`data/property.yaml`: priority-ordered rectangles, a perimeter band, an off-site region).
When GPS drops out, the last fix is carried forward for up to 3 minutes (the drone was hovering), then a text
hint is used, then "unknown". On the scenarios the generator's hidden zone truth is recovered **100%** of the time.

### Perception cascade
* **Text frames:** the offline parser handles every frame. The LLM is called only when the frame is *hard*:
  unfamiliar vocabulary (novelty against the parser's known words), hedging ("possibly"), groups, or
  something described with no detection. That is about 6% of frames.
* **Real video (offline preprocessing):** sample at N fps → frame-difference change detection (+ optional YOLO
  class-set change) → VLM only on change → cached JSONL replayed by the app.

### Entity memory
Attribute-based re-identification (colour, make, model, body style, plates; garment colour + type, role). A
detection joins an entity when ≥1 distinctive attribute is shared and none conflict. Attribute-less detections
join the most recent entity of that type in the same zone within 5 minutes. A visit ends on "leaving" or after
6 hours of silence (parked cars aren't re-seen on every patrol). Dwell is tracked per zone, which drives loitering.

### Baseline
Hour-of-day histograms per object type, learned from 7 simulated normal days with the *same* perception stack.
A sighting outside the learned activity envelope is anomalous, with a human explanation ("vehicles are normally
seen 07:00–19:00"). It is frozen during a run so an intruder cannot normalise themselves.

### Alerts: two layers
* **L1 rules** (`alerts/rules.yaml`, 13 rules): declarative conditions over a context dict (`_gte`, `_in`,
  `hours`, `keywords_any`, `any_of`). Each rule has a dedup key, a cooldown and an escalation ladder.
  Covers security (loitering, restricted zone at night, suspicious behaviour, baseline anomaly, repeat visitor,
  ambiguous detection) and safety (fire/smoke, gate left open, low battery, high wind, geofence, GPS lost, altitude).
* **L2 reasoner** (`alerts/reasoner.py`): for new or escalated MEDIUM+ alerts, the LLM reads the entity's visit
  history, the last 15 frames and the hourly digest. It writes an assessment and one actionable recommendation.
  Offline, a template builds the assessment from memory ("visited 3 times (earlier: 08:12, 13:40)").

## Scaling

| Concern | Prototype | At fleet scale |
|---|---|---|
| Transport | in-process asyncio, one task per replay | Redis Streams / Kafka / NATS, partitioned by `site_id/drone_id`; one stateless worker per stream |
| Perception cost | parser + LLM on ~6% of frames; VLM only on scene change | same cascade; detector on the dock (edge), VLM/LLM in the cloud; batch + cache |
| Frame index | SQLite + FTS5 | Postgres + TimescaleDB (telemetry hypertable), pgvector or Qdrant for embeddings, S3 for thumbnails/clips |
| Entity memory | in-process dict | Redis per site with TTL; cross-day re-id for repeat visitors |
| Context | rolling window + hourly digests | hierarchy 10 min → hour → day digests; the LLM never sees raw history |
| Reliability | timeout, retry, cache, circuit breaker, offline fallback | same + dead-letter queue, per-tenant rate limits, alert delivery with acks |
| Alert fatigue | dedup, cooldown, escalation, one alert per entity per rule | incident grouping across rules, operator feedback to tune thresholds |

Measured on the prototype: about 0.5 ms per frame offline. Dedup reduced raw rule triggers to fewer than half as
many alerts. See the *Evaluation* tab.
