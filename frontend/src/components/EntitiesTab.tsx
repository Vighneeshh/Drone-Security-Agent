import { useEffect, useMemo, useState } from 'react'
import type { Alert, Entity } from '../api'
import { api, hhmm } from '../api'
import { Card, Empty, Pill, SevBadge } from './ui'

const TYPE_ICON: Record<string, string> = { person: '🧍', vehicle: '🚗', animal: '🐾', hazard: '🔥', gate: '🚧' }
// Position on the 06:00 -> 06:00 day axis, 0..1
const dayPos = (ts: string) => {
  const h = +ts.slice(11, 13), m = +ts.slice(14, 16)
  return ((((h * 60 + m) - 360) + 1440) % 1440) / 1440
}

/** Entity memory: each tracked entity with a visit timeline across the day. */
export default function EntitiesTab({ runId, entities, alerts, onFrame }: {
  runId: string; entities: Entity[]; alerts: Alert[]; onFrame: (id: number) => void
}) {
  const [type, setType] = useState('all')
  const [sel, setSel] = useState<string | null>(null)
  const [detail, setDetail] = useState<Entity | null>(null)
  const list = useMemo(() => entities
    .filter((e) => e.type !== 'gate' && (type === 'all' || e.type === type))
    .sort((a, b) => b.alert_ids.length - a.alert_ids.length || b.visit_count - a.visit_count || b.sighting_count - a.sighting_count),
  [entities, type])
  useEffect(() => { setSel(null); setDetail(null) }, [runId])
  useEffect(() => { if (sel) api.entity(runId, sel).then(setDetail).catch(() => setDetail(null)) }, [runId, sel, entities])
  const alertById = new Map(alerts.map((a) => [a.id, a]))
  const ticks = ['06', '09', '12', '15', '18', '21', '00', '03', '06']

  return (
    <div className="grid grid-cols-12 gap-4 h-full min-h-0">
      <Card className="col-span-12 xl:col-span-8" title="Tracked entities · re-identified by attributes"
        right={<div className="flex rounded-lg border border-line overflow-hidden text-[12px]">
          {['all', 'person', 'vehicle', 'animal', 'hazard'].map((t) => (
            <button key={t} onClick={() => setType(t)} className={`px-2.5 py-1 ${type === t ? 'bg-accent/15 text-accent' : 'text-dim hover:bg-white/5'}`}>{t}</button>
          ))}
        </div>} bodyClass="overflow-y-auto">
        <div className="grid grid-cols-[minmax(220px,1.2fr)_3fr] text-[10.5px] text-faint px-4 pt-2 sticky top-0 bg-panel z-10 pb-1 border-b border-line">
          <span>Entity · visits</span>
          <div className="relative h-4">{ticks.map((t, i) => <span key={i} className="absolute -translate-x-1/2" style={{ left: `${(i / 8) * 100}%` }}>{t}:00</span>)}</div>
        </div>
        {list.length === 0 ? <Empty>No entities yet.</Empty> : list.map((e) => (
          <button key={e.id} onClick={() => setSel(e.id)}
            className={`w-full grid grid-cols-[minmax(220px,1.2fr)_3fr] items-center px-4 py-2 border-b border-line/50 text-left hover:bg-white/[0.03] ${sel === e.id ? 'bg-accent/5' : ''}`}>
            <div className="min-w-0 pr-3">
              <div className="text-[13px] font-medium truncate">{TYPE_ICON[e.type] ?? '•'} {e.label}</div>
              <div className="text-[11px] text-faint flex gap-2">
                <span className="font-mono">{e.id}</span><span>{e.visit_count} visit{e.visit_count === 1 ? '' : 's'}</span>
                <span>{e.sighting_count} sightings</span>
                {e.alert_ids.length > 0 && <span className="text-sev-high">⚠ {e.alert_ids.length} alert{e.alert_ids.length > 1 ? 's' : ''}</span>}
              </div>
            </div>
            <div className="relative h-6 rounded bg-panel2 border border-line/60">
              <div className="absolute inset-y-0 bg-indigo-500/10" style={{ left: `${dayPos('2026-12-09T22:00')* 100}%`, right: 0 }} title="night (22:00–06:00)" />
              {e.visits.map((v, i) => {
                const a = dayPos(v.start), b = Math.max(dayPos(v.end), a + 0.004)
                const night = dayPos(v.start) >= dayPos('2026-12-09T22:00')
                return <div key={i} className={`absolute top-1 bottom-1 rounded ${night ? 'bg-sev-high' : 'bg-accent'}`}
                  style={{ left: `${a * 100}%`, width: `${Math.max((b - a) * 100, 0.6)}%` }}
                  title={`visit ${i + 1}: ${hhmm(v.start)}–${hhmm(v.end)} · ${v.zones.join(' → ')}`} />
              })}
            </div>
          </button>
        ))}
      </Card>
      <Card className="col-span-12 xl:col-span-4" title="Entity timeline" bodyClass="overflow-y-auto p-4">
        {!detail ? <Empty>Select an entity to see its full timeline.</Empty> : (
          <div className="space-y-3 text-[13px]">
            <div>
              <div className="text-lg font-semibold">{TYPE_ICON[detail.type]} {detail.label}</div>
              <div className="flex flex-wrap gap-1.5 mt-1">
                {Object.entries(detail.attributes).filter(([k]) => k !== 'state').map(([k, v]) => <Pill key={k}>{k}: {v}</Pill>)}
              </div>
            </div>
            <p className="text-dim">
              {detail.visit_count} visit{detail.visit_count === 1 ? '' : 's'}:{' '}
              {detail.visits.map((v, i) => <span key={i} className="font-mono">{i ? ', ' : ''}{hhmm(v.start)}{dayPos(v.start) >= dayPos('2026-12-09T22:00') ? ' ⚠' : ''}</span>)}
            </p>
            {detail.alert_ids.length > 0 && (
              <div className="space-y-1">
                {detail.alert_ids.map((id) => alertById.get(id)).filter(Boolean).map((a) => (
                  <div key={a!.id} className="flex gap-2 items-start text-[12px]"><SevBadge s={a!.severity} /><span>{a!.message}</span></div>
                ))}
              </div>
            )}
            <ol className="relative border-l border-line ml-1.5 space-y-2">
              {(detail.sightings ?? []).map((s, i) => (
                <li key={i} className="pl-4 relative">
                  <span className="absolute -left-[5px] top-1.5 w-2.5 h-2.5 rounded-full bg-accent/70 border border-panel" />
                  <button onClick={() => onFrame(s.frame_id)} className="text-left hover:text-accent">
                    <span className="font-mono text-faint text-[11.5px]">{s.ts.slice(5, 10)} {hhmm(s.ts)} #{s.frame_id}</span>
                    <span className="block text-[12.5px]">{s.zone.replace('_', ' ')}{s.action ? ` · ${s.action}` : ''}</span>
                    <span className="block text-[11.5px] text-faint italic">“{s.text}”</span>
                  </button>
                </li>
              ))}
            </ol>
          </div>
        )}
      </Card>
    </div>
  )
}
