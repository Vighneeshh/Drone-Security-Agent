import { useMemo, useState } from 'react'
import type { EventRow } from '../api'
import { hhmm } from '../api'
import { Empty, input } from './ui'

const KIND_STYLE: Record<string, string> = {
  alert: 'text-sev-high', warning: 'text-amber-300', log: 'text-ink/85',
}

/** Streaming, filterable event log ("Blue Ford F150 truck spotted at Garage, 13:44."). */
export default function EventLog({ events, onFrame }: { events: EventRow[]; onFrame: (id: number) => void }) {
  const [q, setQ] = useState('')
  const [kind, setKind] = useState<string>('all')
  const rows = useMemo(() => {
    const ql = q.toLowerCase()
    return events.filter((e) => (kind === 'all' || e.kind === kind) && (!ql || e.message.toLowerCase().includes(ql))).slice().reverse()
  }, [events, q, kind])
  return (
    <div className="flex flex-col h-full min-h-0">
      <div className="flex gap-2 px-3 py-2 border-b border-line">
        <input className={`${input} flex-1`} placeholder="Filter log… (e.g. truck, garage, hoodie)" value={q} onChange={(e) => setQ(e.target.value)} />
        <div className="flex rounded-lg border border-line overflow-hidden text-[12px]">
          {['all', 'log', 'alert', 'warning'].map((k) => (
            <button key={k} onClick={() => setKind(k)} className={`px-2.5 ${kind === k ? 'bg-accent/15 text-accent' : 'text-dim hover:bg-white/5'}`}>{k}</button>
          ))}
        </div>
      </div>
      <div className="flex-1 overflow-y-auto font-mono text-[12px]">
        {rows.length === 0 ? <Empty>No events match.</Empty> : rows.map((e) => (
          <button key={e.id} onClick={() => onFrame(e.frame_id)}
            className="w-full text-left flex gap-3 px-3 py-1 hover:bg-white/[0.03] border-b border-line/40">
            <span className="text-faint shrink-0">{e.ts.slice(5, 10)} {hhmm(e.ts)}</span>
            <span className={`shrink-0 w-14 uppercase text-[10px] pt-0.5 ${KIND_STYLE[e.kind] ?? ''}`}>{e.severity ?? e.kind}</span>
            <span className={KIND_STYLE[e.kind] ?? ''}>{e.message}</span>
            <span className="ml-auto text-faint shrink-0">#{e.frame_id}</span>
          </button>
        ))}
      </div>
    </div>
  )
}
