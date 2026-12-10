import type { Meta } from '../api'
import { Card } from './ui'

const STAGES = [
  { t: 'Ingest', d: 'Frame text (or VLM caption) + telemetry tick. Malformed / out-of-order / missing telemetry is flagged, never fatal.' },
  { t: 'Telemetry → Zone', d: 'GPS → local metres → camera footprint (alt / tan 60° along heading) → zone polygon. Carries the fix forward over short GPS gaps.' },
  { t: 'Perception', d: 'Regex/attribute parser for every frame; LLM only when the frame is "hard" (unfamiliar words, hedging, groups). ~6% of frames.' },
  { t: 'Entity memory', d: 'Re-identify by attributes (colour, make, model, body, garment), else by space-time continuity. Visits, dwell, timelines.' },
  { t: 'Baseline', d: 'Activity envelope per object type learned from 7 normal days. Rare hour → anomaly with an explanation.' },
  { t: 'Rules (L1)', d: '13 YAML rules: security + drone safety. Dedup key, cooldown, escalation ladder.' },
  { t: 'Reasoner (L2)', d: 'MEDIUM+ alerts: LLM (or template) reads entity history + recent frames + hourly digest → assessment + recommendation.' },
  { t: 'Index', d: 'SQLite: frames, frame_objects (type/zone/time indexes), events, alerts, entities + FTS5. Embedding rerank in LLM mode.' },
  { t: 'Stream / Ask', d: 'SSE to this dashboard. Q&A agent (ReAct over 6 tools) answers with cited frames.' },
]

const SCALE = [
  ['Many docks', 'Partition streams by site_id / drone_id; one stateless worker per stream; in-process queue → Redis Streams / Kafka / NATS.'],
  ['Storage', 'SQLite → Postgres + TimescaleDB (telemetry) + pgvector / Qdrant (embeddings); thumbnails & clips in S3.'],
  ['Cost', 'Cascade: change detection → cheap detector → VLM/LLM only on change or hard frames (measured: ~6% of text frames; see real-video run for VLM-call reduction).'],
  ['Edge vs cloud', 'Detection + telemetry rules on the dock (low latency, works offline); reasoning, memory and search in the cloud.'],
  ['Long videos', 'Rolling window (last 15 frames) + hourly digests → daily digest; the LLM never sees raw history.'],
  ['Entity memory', 'Per-site entity store in Redis with TTL; cross-day re-identification for repeat visitors.'],
  ['Reliability', 'Every LLM call: schema-validated JSON, timeout, retry, disk cache, circuit breaker, offline fallback.'],
]

export default function HowItWorks({ meta }: { meta: Meta }) {
  return (
    <div className="grid grid-cols-12 gap-4">
      <Card className="col-span-12" title="Per-frame pipeline">
        <div className="p-4 flex flex-wrap items-stretch gap-2">
          {STAGES.map((s, i) => (
            <div key={s.t} className="flex items-stretch gap-2">
              <div className="w-48 rounded-lg border border-line bg-panel2 p-3">
                <div className="text-[11px] text-accent font-mono">{String(i + 1).padStart(2, '0')}</div>
                <div className="font-semibold text-[13.5px]">{s.t}</div>
                <p className="text-[11.5px] text-dim mt-1 leading-snug">{s.d}</p>
              </div>
              {i < STAGES.length - 1 && <div className="self-center text-faint">→</div>}
            </div>
          ))}
        </div>
      </Card>
      <Card className="col-span-12 lg:col-span-7" title="Scaling to a fleet">
        <table className="w-full text-[13px]">
          <tbody>
            {SCALE.map(([k, v]) => (
              <tr key={k} className="border-b border-line/50 align-top">
                <td className="px-4 py-2 font-medium whitespace-nowrap">{k}</td><td className="px-4 py-2 text-dim">{v}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      <Card className="col-span-12 lg:col-span-5" title="Learned normal pattern (baseline)">
        <div className="p-4 space-y-3 text-[13px]">
          {Object.entries(meta.baseline).map(([type, b]) => {
            const max = Math.max(1, ...b.hist)
            return (
              <div key={type}>
                <div className="flex justify-between"><span className="capitalize">{type}</span><span className="text-dim font-mono text-[12px]">normal {b.normal_hours}</span></div>
                <div className="flex items-end gap-[2px] h-10 mt-1" role="img" aria-label={`${type} sightings by hour`}>
                  {b.hist.map((c, h) => (
                    <div key={h} className="flex-1 rounded-t-[3px] bg-[#338ced]" title={`${String(h).padStart(2, '0')}:00 · ${c} sightings`}
                      style={{ height: `${Math.max(c ? 8 : 2, (c / max) * 100)}%`, opacity: c ? 1 : 0.2 }} />
                  ))}
                </div>
                <div className="flex justify-between text-[10px] text-faint font-mono"><span>00</span><span>06</span><span>12</span><span>18</span><span>23</span></div>
              </div>
            )
          })}
          <p className="text-[11.5px] text-faint">Learned from 7 simulated normal days. Deliberately not updated during a run, so a repeat intruder can't teach the agent that 2 a.m. visits are normal.</p>
        </div>
      </Card>
    </div>
  )
}
