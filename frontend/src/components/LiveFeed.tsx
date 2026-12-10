import { Battery, Compass, Mountain, Wind, MapPin, Cpu, AlertTriangle } from 'lucide-react'
import type { FrameRow } from '../api'
import { hhmm } from '../api'
import { Empty, Pill } from './ui'

const TYPE_ICON: Record<string, string> = { person: '🧍', vehicle: '🚗', animal: '🐾', hazard: '🔥', gate: '🚧', object: '📦' }

function Gauge({ icon, label, value, warn }: { icon: React.ReactNode; label: string; value: string; warn?: boolean }) {
  return (
    <div className={`flex items-center gap-2 px-2.5 py-1.5 rounded-lg border ${warn ? 'border-sev-high/60 bg-sev-high/10' : 'border-line bg-panel2'}`}>
      <span className={warn ? 'text-sev-high' : 'text-faint'}>{icon}</span>
      <div className="leading-tight min-w-0">
        <div className="text-[10px] uppercase tracking-wider text-faint">{label}</div>
        <div className="text-[13px] font-semibold tabular-nums">{value}</div>
      </div>
    </div>
  )
}

/** The "current frame" panel: caption card (or real thumbnail), detections, telemetry and fused zone. */
export default function LiveFeed({ frame, live }: { frame?: FrameRow; live: boolean }) {
  if (!frame) return <Empty>No frame yet. Start a replay or pick a frame.</Empty>
  const t = frame.telemetry
  const thumb = frame.thumbnail ? `/media/${frame.thumbnail}` : null
  return (
    <div className="p-3 flex flex-col gap-3 h-full">
      <div key={frame.frame_id} className="relative rounded-lg overflow-hidden border border-line bg-[#05080c] flash-in">
        {thumb ? (
          <img src={thumb} alt={frame.description} className="w-full aspect-video object-cover" />
        ) : (
          <div className="aspect-[16/7] flex items-center justify-center px-6 bg-[radial-gradient(ellipse_at_center,#0d1b2a_0%,#05080c_70%)]">
            <p className="text-center text-[15px] leading-snug text-ink/90 font-medium">“{frame.description || '— empty frame —'}”</p>
          </div>
        )}
        <div className="absolute top-2 left-2 flex gap-1.5">
          {live && <span className="px-1.5 py-0.5 rounded bg-red-600 text-white text-[10px] font-bold tracking-wider">● LIVE</span>}
          <span className="px-1.5 py-0.5 rounded bg-black/60 text-[11px] font-mono">FRAME {frame.frame_id}</span>
        </div>
        <div className="absolute top-2 right-2 px-1.5 py-0.5 rounded bg-black/60 text-[11px] font-mono">
          {frame.ts.slice(0, 10)} {hhmm(frame.ts)}
        </div>
        <div className="absolute bottom-2 left-2 flex items-center gap-1 px-2 py-0.5 rounded bg-black/70 text-[12px]">
          <MapPin size={12} className="text-accent" /> {frame.zone_name}
          <span className="text-faint">· zone from {frame.zone_source.replace('_', ' ')}</span>
        </div>
      </div>
      <div className="flex flex-wrap gap-1.5 min-h-6">
        {frame.detections.length === 0 && <span className="text-faint text-[12px]">No objects detected</span>}
        {frame.detections.map((d, i) => (
          <span key={i} className={`px-2 py-0.5 rounded-md border text-[12px] ${d.confidence < 0.6 ? 'border-amber-500/40 text-amber-200' : 'border-line bg-panel2'}`}
            title={`${d.type} · conf ${d.confidence} · ${JSON.stringify(d.attributes)}`}>
            {TYPE_ICON[d.type] ?? '•'} {d.label}{d.action ? <span className="text-faint"> · {d.action}</span> : null}
            {d.entity_id && <span className="text-faint font-mono text-[10px]"> {d.entity_id}</span>}
          </span>
        ))}
      </div>
      <div className="grid grid-cols-4 gap-2">
        <Gauge icon={<Mountain size={15} />} label="Alt" value={t?.alt_m != null ? `${t.alt_m} m` : '—'} warn={t?.alt_m != null && (t.alt_m > 80 || t.alt_m < 20)} />
        <Gauge icon={<Battery size={15} />} label="Battery" value={t?.battery_pct != null ? `${Math.round(t.battery_pct)}%` : '—'} warn={(t?.battery_pct ?? 100) <= 25} />
        <Gauge icon={<Wind size={15} />} label="Wind" value={t?.wind_mps != null ? `${t.wind_mps} m/s` : '—'} warn={(t?.wind_mps ?? 0) >= 10} />
        <Gauge icon={<Compass size={15} />} label="Heading" value={t?.heading != null ? `${Math.round(t.heading)}°` : t ? 'no GPS' : '—'} warn={!t || t.gps_fix === false} />
      </div>
      <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
        <Pill tone={frame.perception === 'llm' ? 'accent' : 'default'} title="Which perception path handled this frame">
          <Cpu size={11} /> perception: {frame.perception}
        </Pill>
        {frame.warnings.map((w, i) => <Pill key={i} tone="warn" title={w}><AlertTriangle size={11} /> {w.length > 60 ? w.slice(0, 60) + '…' : w}</Pill>)}
      </div>
    </div>
  )
}
