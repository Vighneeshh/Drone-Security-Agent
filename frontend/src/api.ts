// Typed client for the FastAPI backend.

export type Severity = 'INFO' | 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL'

export interface Telemetry {
  lat?: number | null; lon?: number | null; alt_m?: number | null; heading?: number | null
  battery_pct?: number | null; wind_mps?: number | null; gps_fix?: boolean
}
export interface Detection {
  type: string; subtype?: string | null; attributes: Record<string, string>; action?: string | null
  confidence: number; text: string; entity_id?: string | null; label: string
}
export interface FrameRow {
  run_id: string; frame_id: number; ts: string; zone: string; zone_name: string; zone_source: string
  description: string; labels: string; objects: string; telemetry: Telemetry | null; detections: Detection[]
  thumbnail?: string | null; perception: string; alert_count: number
  pos?: { x: number | null; y: number | null; vx: number | null; vy: number | null } | null
  warnings: string[]
}
export interface Escalation { ts: string; from: Severity; to: Severity; reason: string; frame_id: number }
export interface Alert {
  id: string; run_id: string; rule_id: string; category: string; severity: Severity; title: string; message: string
  zone_id?: string | null; entity_id?: string | null; first_ts: string; last_ts: string; frame_ids: number[]
  count: number; escalations: Escalation[]; recommendation: string; assessment: string
  reasoned_by: 'rules' | 'llm'; status: 'open' | 'acknowledged'
}
export interface Visit { start: string; end: string; zones: string[]; frames: number[]; closed: boolean }
export interface Entity {
  id: string; type: string; subtype?: string | null; label: string; attributes: Record<string, string>
  first_seen: string; last_seen: string; zone: string; visit_count: number; sighting_count: number
  alert_ids: string[]; visits: Visit[]
  sightings?: { ts: string; frame_id: number; zone: string; action?: string | null; text: string }[]
}
export interface Run {
  id: string; source: string; title: string; status: string; speed: number; frames_total: number
  frames_done: number; mode: string; kind: string; description: string
}
export interface Zone {
  id: string; name: string; x_min: number; y_min: number; x_max: number; y_max: number; band_m: number
  default: boolean; restricted_at_night: boolean
}
export interface Meta {
  site: { name: string; site_id: string; bounds: [number, number, number, number]; dock: [number, number]; geofence_buffer: number }
  zones: Zone[]; mode: 'llm' | 'offline'; provider?: string | null; model?: string | null
  llm_stats: Record<string, number>; baseline: Record<string, { normal_hours: string; hist: number[] }>
  default_run: string
}
export interface EventRow { id: number; ts: string; frame_id: number; kind: string; message: string; zone: string; severity?: string }
export interface Summary {
  one_sentence: string; detailed: string; key_incidents: string[]; mode: string
  stats: { frames: number; alerts_by_severity: Record<string, number>; entities_by_type: Record<string, number>; perception_sources: Record<string, number> }
  timeline: { hour: string; frames: number; objects: number; alerts: number }[]
  context: { recent: string[]; hours: string[] }
}
export interface Answer {
  answer: string; mode: string
  citations: { frame_id: number; ts: string; zone: string; description: string }[]
  tool_calls: { tool: string; args?: unknown; thought?: string }[]
}
export interface FrameResult {
  run_id: string; frame_id: number; ts: string; description: string; telemetry: Telemetry | null
  zone: { zone_id: string; zone_name: string; source: string; x?: number | null; y?: number | null; view_x?: number | null; view_y?: number | null }
  detections: Detection[]; logs: string[]; new_alerts: Alert[]; updated_alerts: Alert[]
  perception_source: string; thumbnail?: string | null; warnings: string[]; latency_ms: number
}

async function j<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...init })
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`)
  return r.json() as Promise<T>
}
const qs = (o: Record<string, string | number | undefined | null>) =>
  new URLSearchParams(Object.entries(o).filter(([, v]) => v !== undefined && v !== null && v !== '').map(([k, v]) => [k, String(v)])).toString()

export const api = {
  meta: () => j<Meta>('/api/meta'),
  runs: () => j<Run[]>('/api/runs'),
  sources: () => j<{ id: string; kind: string; name: string; title: string; description: string; frames: number }[]>('/api/sources'),
  startRun: (source: string, speed: number) => j<Run>('/api/runs', { method: 'POST', body: JSON.stringify({ source, speed }) }),
  control: (id: string, action: string, speed?: number) =>
    j<Run>(`/api/runs/${id}/control`, { method: 'POST', body: JSON.stringify({ action, speed }) }),
  frames: (run_id: string, f: { ts_from?: string; ts_to?: string; object?: string; zone?: string } = {}) =>
    j<FrameRow[]>(`/api/frames?${qs({ run_id, ...f, limit: 2000 })}`),
  frame: (run_id: string, id: number) => j<FrameRow & { alerts: Alert[] }>(`/api/frames/${run_id}/${id}`),
  alerts: (run_id: string) => j<Alert[]>(`/api/alerts?${qs({ run_id })}`),
  ack: (run_id: string, id: string) => j<Alert>(`/api/alerts/${id}/ack?${qs({ run_id })}`, { method: 'POST' }),
  entities: (run_id: string) => j<Entity[]>(`/api/entities?${qs({ run_id })}`),
  entity: (run_id: string, id: string) => j<Entity>(`/api/entities/${id}?${qs({ run_id })}`),
  events: (run_id: string) => j<EventRow[]>(`/api/events?${qs({ run_id })}`),
  search: (run_id: string, q: string) =>
    j<{ results: FrameRow[]; total: number; method: string; understood: Record<string, unknown> }>(`/api/search?${qs({ run_id, q, limit: 30 })}`),
  ask: (run_id: string, question: string) => j<Answer>('/api/ask', { method: 'POST', body: JSON.stringify({ run_id, question }) }),
  summary: (run_id: string) => j<Summary>(`/api/summary?${qs({ run_id })}`),
  inject: (body: { run_id?: string; description: string; zone?: string; ts?: string; telemetry?: Record<string, number> }) =>
    j<FrameResult & { run_id: string }>('/api/frames', { method: 'POST', body: JSON.stringify(body) }),
  evaluation: () => j<Record<string, EvalReport>>('/api/eval'),
  rules: () => j<{ yaml: string }>('/api/rules'),
}

export interface PRF { precision: number; recall: number; f1: number; tp: number; fp: number; fn: number }
export interface EvalReport {
  mode: string; generated_at: string; overall: PRF; per_rule: Record<string, PRF>
  severity_accuracy: number; entity_accuracy: number; zone_accuracy: number
  dedup: { raw_triggers: number; alerts: number; absorbed: number }
  latency_ms_mean: number; frames: number; llm_frames: number
  scenarios: { scenario: string; frames: number; expected: number; raised: number; metrics: PRF; llm_frames: number
    false_positives: { rule_id: string; zone: string; ts: string; message: string }[]
    missed: { rule_id: string; zone: string | null; ts: string }[] }[]
}

export function resultToRow(r: FrameResult): FrameRow {
  return {
    run_id: r.run_id, frame_id: r.frame_id, ts: r.ts, zone: r.zone.zone_id, zone_name: r.zone.zone_name,
    zone_source: r.zone.source, description: r.description, labels: r.detections.map((d) => d.label).join(', '),
    objects: '', telemetry: r.telemetry, detections: r.detections, thumbnail: r.thumbnail, perception: r.perception_source,
    alert_count: r.new_alerts.length, warnings: r.warnings,
    pos: { x: r.zone.x ?? null, y: r.zone.y ?? null, vx: r.zone.view_x ?? null, vy: r.zone.view_y ?? null },
  }
}

export const hhmm = (ts: string) => ts.slice(11, 16)
export const SEV_ORDER: Severity[] = ['INFO', 'LOW', 'MEDIUM', 'HIGH', 'CRITICAL']
