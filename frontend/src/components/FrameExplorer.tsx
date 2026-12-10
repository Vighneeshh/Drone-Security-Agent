import { useEffect, useMemo, useState } from 'react'
import { Search, X } from 'lucide-react'
import type { FrameRow, Meta } from '../api'
import { api, hhmm } from '../api'
import { Button, Empty, Pill, input, select } from './ui'

// Day axis in 15-minute steps from 06:00 to 06:00 next day.
const STEPS = 96
const stepLabel = (i: number) => {
  const m = (6 * 60 + i * 15) % (24 * 60)
  return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`
}
const stepOf = (ts: string) => {
  const h = +ts.slice(11, 13), m = +ts.slice(14, 16)
  return Math.floor((((h * 60 + m) - 360 + 1440) % 1440) / 15)
}

/** Frame index explorer: time range, object and zone filters, semantic search. */
export default function FrameExplorer({ meta, runId, frames, onOpen }: {
  meta: Meta; runId: string; frames: FrameRow[]; onOpen: (f: FrameRow) => void
}) {
  const [range, setRange] = useState<[number, number]>([0, STEPS])
  const [obj, setObj] = useState('')
  const [zone, setZone] = useState('')
  const [onlyObjects, setOnlyObjects] = useState(true)
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<{ ids: number[]; method: string; understood: Record<string, unknown> } | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { setHits(null); setQ('') }, [runId])

  const objectOptions = useMemo(() => {
    const s = new Set<string>()
    frames.forEach((f) => f.detections.forEach((d) => { s.add(d.type); if (d.subtype) s.add(d.subtype) }))
    return [...s].sort()
  }, [frames])

  const rows = useMemo(() => {
    let r = frames.filter((f) => { const s = stepOf(f.ts); return s >= range[0] && s < range[1] })
    if (obj) r = r.filter((f) => f.detections.some((d) => d.type === obj || d.subtype === obj || d.label.toLowerCase().includes(obj)))
    if (zone) r = r.filter((f) => f.zone === zone)
    if (onlyObjects && !hits) r = r.filter((f) => f.detections.length || f.alert_count || f.warnings.length)
    if (hits) {
      const order = new Map(hits.ids.map((id, i) => [id, i]))
      r = r.filter((f) => order.has(f.frame_id)).sort((a, b) => order.get(a.frame_id)! - order.get(b.frame_id)!)
    }
    return r
  }, [frames, range, obj, zone, onlyObjects, hits])

  async function runSearch() {
    if (!q.trim()) { setHits(null); return }
    setBusy(true)
    try {
      const r = await api.search(runId, q)
      setHits({ ids: r.results.map((f) => f.frame_id), method: r.method, understood: r.understood })
    } finally { setBusy(false) }
  }

  return (
    <div className="flex flex-col h-full min-h-0">
      <div className="p-3 border-b border-line space-y-2.5">
        <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); runSearch() }}>
          <div className="relative flex-1">
            <Search size={14} className="absolute left-2.5 top-2 text-faint" />
            <input className={`${input} w-full pl-8`} value={q} onChange={(e) => setQ(e.target.value)}
              placeholder='Semantic search: "anyone near the garage at night", "pickup truck", "smoke"' />
          </div>
          <Button type="submit" variant="primary" disabled={busy}>{busy ? 'Searching…' : 'Search'}</Button>
          {hits && <Button onClick={() => { setHits(null); setQ('') }}><X size={13} /> Clear</Button>}
        </form>
        {hits && (
          <div className="flex flex-wrap gap-1.5 text-[11px] items-center">
            <span className="text-faint">Understood as:</span>
            {Object.entries(hits.understood).filter(([, v]) => v && (!Array.isArray(v) || v.length)).map(([k, v]) => (
              <Pill key={k} tone="accent">{k}: {Array.isArray(v) ? v.join(', ') : String(v)}</Pill>
            ))}
            <Pill>{hits.method}</Pill>
          </div>
        )}
        <div className="flex flex-wrap items-center gap-3">
          <select className={select} value={obj} onChange={(e) => setObj(e.target.value)}>
            <option value="">All objects</option>
            {objectOptions.map((o) => <option key={o} value={o}>{o}</option>)}
          </select>
          <select className={select} value={zone} onChange={(e) => setZone(e.target.value)}>
            <option value="">All zones</option>
            {meta.zones.map((z) => <option key={z.id} value={z.id}>{z.name}</option>)}
            <option value="offsite">Off-site</option>
          </select>
          <label className="flex items-center gap-1.5 text-[12px] text-dim">
            <input type="checkbox" checked={onlyObjects} onChange={(e) => setOnlyObjects(e.target.checked)} /> hide empty patrol frames
          </label>
          <div className="flex items-center gap-2 ml-auto text-[12px] text-dim">
            <span className="font-mono w-11 text-right">{stepLabel(range[0])}</span>
            <div className="flex flex-col w-48">
              <input type="range" min={0} max={STEPS} value={range[0]} onChange={(e) => setRange([Math.min(+e.target.value, range[1] - 1), range[1]])} />
              <input type="range" min={0} max={STEPS} value={range[1]} onChange={(e) => setRange([range[0], Math.max(+e.target.value, range[0] + 1)])} />
            </div>
            <span className="font-mono w-11">{stepLabel(range[1])}</span>
          </div>
        </div>
      </div>
      <div className="flex-1 overflow-auto">
        {rows.length === 0 ? <Empty>No frames match these filters.</Empty> : (
          <table className="w-full text-[12.5px]">
            <thead className="sticky top-0 bg-panel z-10 text-[11px] uppercase tracking-wider text-faint">
              <tr className="border-b border-line">
                {['#', 'Time', 'Zone', 'Description', 'Objects', 'Alerts', 'Perception'].map((h) => <th key={h} className="text-left font-medium px-3 py-2">{h}</th>)}
              </tr>
            </thead>
            <tbody>
              {rows.map((f) => (
                <tr key={f.frame_id} onClick={() => onOpen(f)} className="border-b border-line/50 hover:bg-white/[0.03] cursor-pointer">
                  <td className="px-3 py-1.5 font-mono text-faint">{f.frame_id}</td>
                  <td className="px-3 py-1.5 font-mono whitespace-nowrap">{f.ts.slice(5, 10)} {hhmm(f.ts)}</td>
                  <td className="px-3 py-1.5 whitespace-nowrap">{f.zone_name}</td>
                  <td className="px-3 py-1.5 text-dim max-w-md truncate" title={f.description}>{f.description || <i className="text-faint">empty</i>}</td>
                  <td className="px-3 py-1.5 max-w-xs truncate" title={f.labels}>{f.labels}</td>
                  <td className="px-3 py-1.5">{f.alert_count ? <span className="text-sev-high font-semibold">{f.alert_count}</span> : <span className="text-faint">–</span>}</td>
                  <td className="px-3 py-1.5"><Pill tone={f.perception === 'llm' ? 'accent' : 'default'}>{f.perception}</Pill></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <div className="px-3 py-1.5 border-t border-line text-[11px] text-faint">{rows.length} of {frames.length} frames · indexed in SQLite (time, object, zone) + FTS5</div>
    </div>
  )
}
