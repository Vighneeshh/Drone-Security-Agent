import { useEffect, useState } from 'react'
import { X } from 'lucide-react'
import type { Alert, FrameRow } from '../api'
import { api, hhmm } from '../api'
import LiveFeed from './LiveFeed'
import { SevBadge } from './ui'

/** Side drawer with everything indexed for one frame. */
export default function FrameDrawer({ runId, frame, onClose }: { runId: string; frame: FrameRow; onClose: () => void }) {
  const [detail, setDetail] = useState<(FrameRow & { alerts: Alert[] }) | null>(null)
  useEffect(() => { api.frame(runId, frame.frame_id).then(setDetail).catch(() => setDetail(null)) }, [runId, frame.frame_id])
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [onClose])
  const f = detail ?? frame
  return (
    <div className="fixed inset-0 z-40 flex justify-end" onClick={onClose}>
      <div className="absolute inset-0 bg-black/50" />
      <aside className="relative w-full max-w-xl h-full bg-panel border-l border-line overflow-y-auto" onClick={(e) => e.stopPropagation()}>
        <header className="flex items-center h-12 px-4 border-b border-line sticky top-0 bg-panel z-10">
          <h3 className="font-semibold">Frame #{f.frame_id} <span className="text-faint font-normal">· {f.ts.slice(0, 10)} {hhmm(f.ts)}</span></h3>
          <button className="ml-auto p-1 text-dim hover:text-ink" onClick={onClose} aria-label="Close"><X size={18} /></button>
        </header>
        <LiveFeed frame={f} live={false} />
        {detail && detail.alerts.length > 0 && (
          <div className="px-4 pb-3">
            <div className="text-[11px] uppercase tracking-wider text-faint mb-1.5">Alerts touching this frame</div>
            <ul className="space-y-1.5">
              {detail.alerts.map((a) => (
                <li key={a.id} className="flex gap-2 items-start text-[12.5px]"><SevBadge s={a.severity} /><span>{a.message}</span></li>
              ))}
            </ul>
          </div>
        )}
        <div className="px-4 pb-6">
          <div className="text-[11px] uppercase tracking-wider text-faint mb-1.5">Indexed record (structured)</div>
          <pre className="text-[11px] font-mono bg-[#05080c] border border-line rounded-lg p-3 overflow-x-auto text-dim">
            {JSON.stringify({ zone: f.zone, zone_source: f.zone_source, position_m: f.pos, telemetry: f.telemetry,
              detections: f.detections.map(({ text: _t, ...d }) => d), perception: f.perception, warnings: f.warnings }, null, 2)}
          </pre>
        </div>
      </aside>
    </div>
  )
}
