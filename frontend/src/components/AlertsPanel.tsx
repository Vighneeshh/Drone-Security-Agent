import { useState } from 'react'
import { Check, ChevronDown, ChevronRight, Sparkles, TrendingUp } from 'lucide-react'
import type { Alert } from '../api'
import { SEV_ORDER, hhmm } from '../api'
import { Empty, SevBadge, SEV_COLOR } from './ui'

/** Alerts, most severe first: escalation history, reasoning, recommendation, acknowledge. */
export default function AlertsPanel({ alerts, onAck, onFrame }: {
  alerts: Alert[]; onAck: (a: Alert) => void; onFrame: (id: number) => void
}) {
  const [open, setOpen] = useState<string | null>(null)
  const sorted = [...alerts].sort((a, b) =>
    (a.status === 'acknowledged' ? 1 : 0) - (b.status === 'acknowledged' ? 1 : 0) ||
    SEV_ORDER.indexOf(b.severity) - SEV_ORDER.indexOf(a.severity) || b.first_ts.localeCompare(a.first_ts))
  if (!alerts.length) return <Empty>No alerts: all quiet. (A normal day should look like this.)</Empty>
  return (
    <ul className="divide-y divide-line">
      {sorted.map((a) => {
        const isOpen = open === a.id
        return (
          <li key={a.id} className={`relative ${a.status === 'acknowledged' ? 'opacity-50' : ''}`}>
            <span className="absolute left-0 top-0 bottom-0 w-[3px]" style={{ background: SEV_COLOR[a.severity] }} />
            <button className="w-full text-left pl-4 pr-3 py-2.5 hover:bg-white/[0.03]" onClick={() => setOpen(isOpen ? null : a.id)}>
              <div className="flex items-center gap-2">
                {isOpen ? <ChevronDown size={14} className="text-faint" /> : <ChevronRight size={14} className="text-faint" />}
                <SevBadge s={a.severity} />
                <span className="text-[13px] font-semibold truncate">{a.title}</span>
                <span className="ml-auto text-[11px] font-mono text-faint shrink-0">{hhmm(a.first_ts)}</span>
              </div>
              <p className="text-[12.5px] text-dim mt-1 pl-5 leading-snug">{a.message}</p>
              <div className="flex gap-2 pl-5 mt-1 text-[10.5px] text-faint">
                <span>{a.category}</span>
                {a.count > 1 && <span>· {a.count} triggers deduped</span>}
                {a.escalations.length > 0 && <span className="text-sev-high flex items-center gap-0.5"><TrendingUp size={11} /> escalated ×{a.escalations.length}</span>}
                {a.reasoned_by === 'llm' && <span className="text-accent flex items-center gap-0.5"><Sparkles size={11} /> AI-reviewed</span>}
              </div>
            </button>
            {isOpen && (
              <div className="pl-9 pr-3 pb-3 space-y-2 text-[12.5px]">
                {a.escalations.length > 0 && (
                  <div>
                    <div className="text-[10.5px] uppercase tracking-wider text-faint mb-1">Escalation history</div>
                    <ol className="space-y-0.5">
                      {a.escalations.map((e, i) => (
                        <li key={i} className="flex items-center gap-1.5 font-mono text-[11.5px]">
                          <span className="text-faint">{hhmm(e.ts)}</span> {e.from} → <span style={{ color: SEV_COLOR[e.to] }}>{e.to}</span>
                          <span className="text-faint truncate">({e.reason})</span>
                        </li>
                      ))}
                    </ol>
                  </div>
                )}
                {a.assessment && (
                  <div>
                    <div className="text-[10.5px] uppercase tracking-wider text-faint mb-0.5">Assessment (memory + context)</div>
                    <p className="text-ink/90 leading-snug">{a.assessment}</p>
                  </div>
                )}
                <div className="rounded-lg border border-accent/30 bg-accent/5 p-2">
                  <div className="text-[10.5px] uppercase tracking-wider text-accent mb-0.5 flex items-center gap-1">
                    <Sparkles size={11} /> Recommended action
                  </div>
                  <p className="leading-snug">{a.recommendation}</p>
                </div>
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="text-[11px] text-faint">Frames:</span>
                  {a.frame_ids.slice(0, 8).map((f) => (
                    <button key={f} onClick={() => onFrame(f)} className="font-mono text-[11px] px-1.5 rounded bg-panel2 border border-line hover:border-accent/60">#{f}</button>
                  ))}
                  {a.status === 'open' && (
                    <button onClick={() => onAck(a)} className="ml-auto inline-flex items-center gap-1 text-[12px] px-2 py-1 rounded-md border border-emerald-500/40 text-emerald-300 hover:bg-emerald-500/10">
                      <Check size={13} /> Acknowledge
                    </button>
                  )}
                </div>
              </div>
            )}
          </li>
        )
      })}
    </ul>
  )
}
