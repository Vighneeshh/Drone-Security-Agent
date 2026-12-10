import type { Alert, FrameRow, Meta } from '../api'
import { SEV_ORDER } from '../api'
import { SEV_COLOR } from './ui'

const ZONE_FILL: Record<string, string> = {
  main_gate: '#38bdf8', garage: '#a78bfa', generator: '#f87171', parking: '#94a3b8', roof: '#fbbf24',
  dock: '#34d399', garden: '#4ade80',
}

/** Top-down SVG of the property: zones, geofence, drone path + camera footprint, alert pins. */
export default function PropertyMap({ meta, frames, current, alerts, onPick }: {
  meta: Meta; frames: FrameRow[]; current?: FrameRow; alerts: Alert[]; onPick: (f: FrameRow) => void
}) {
  const [bx0, by0, bx1, by1] = meta.site.bounds
  const g = meta.site.geofence_buffer
  const pad = g + 8
  const W = bx1 - bx0 + 2 * pad
  const H = by1 - by0 + 2 * pad
  const X = (x: number) => x - bx0 + pad
  const Y = (y: number) => by1 - y + pad // north up
  const withPos = frames.filter((f) => f.pos && f.pos.x != null)
  const upto = current ? withPos.filter((f) => f.ts <= current.ts) : withPos
  const path = upto.slice(-14)
  const byId = new Map(frames.map((f) => [f.frame_id, f]))
  const pins = new Map<string, { a: Alert; x: number; y: number }>()
  for (const a of alerts) {
    const f = byId.get(a.frame_ids[0])
    if (!f?.pos || f.pos.vx == null || f.pos.vy == null) continue
    const key = `${a.zone_id}`
    const prev = pins.get(key)
    if (!prev || SEV_ORDER.indexOf(a.severity) > SEV_ORDER.indexOf(prev.a.severity)) pins.set(key, { a, x: f.pos.vx, y: f.pos.vy })
  }
  const cur = current?.pos
  const rects = meta.zones.filter((z) => !z.band_m && !z.default)

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-full" role="img" aria-label="Property map with drone position">
      <defs>
        <pattern id="grid" width="10" height="10" patternUnits="userSpaceOnUse">
          <path d="M 10 0 L 0 0 0 10" fill="none" stroke="#16202b" strokeWidth="0.5" />
        </pattern>
      </defs>
      <rect x="0" y="0" width={W} height={H} fill="url(#grid)" />
      <rect x={X(bx0 - g)} y={Y(by1 + g)} width={bx1 - bx0 + 2 * g} height={by1 - by0 + 2 * g}
        fill="none" stroke="#f87171" strokeOpacity="0.35" strokeDasharray="3 3" strokeWidth="0.8" />
      <text x={X(bx0 - g) + 2} y={Y(by1 + g) + 5} fontSize="4" fill="#f87171" fillOpacity="0.6">geofence</text>
      <rect x={X(bx0)} y={Y(by1)} width={bx1 - bx0} height={by1 - by0} fill="#0d1620" stroke="#334155" strokeWidth="1" />
      <rect x={X(bx0) + 5} y={Y(by1) + 5} width={bx1 - bx0 - 10} height={by1 - by0 - 10} fill="none"
        stroke="#475569" strokeOpacity="0.5" strokeWidth="10" />
      <text x={X(bx1) - 3} y={Y(by1) + 7} fontSize="4" fill="#64748b" textAnchor="end">perimeter band</text>
      {rects.map((z) => {
        const active = current?.zone === z.id
        const c = ZONE_FILL[z.id] ?? '#64748b'
        return (
          <g key={z.id}>
            <rect x={X(z.x_min)} y={Y(z.y_max)} width={z.x_max - z.x_min} height={z.y_max - z.y_min} rx="2"
              fill={c} fillOpacity={active ? 0.28 : 0.09} stroke={c} strokeOpacity={active ? 0.95 : 0.4} strokeWidth={active ? 1.2 : 0.6} />
            <text x={X((z.x_min + z.x_max) / 2)} y={Y((z.y_min + z.y_max) / 2) + 1.5} fontSize="5" fill="#cbd5e1"
              fillOpacity={active ? 1 : 0.7} textAnchor="middle" fontWeight={active ? 700 : 500}>{z.name}</text>
            {z.restricted_at_night && (
              <text x={X(z.x_max) - 1.5} y={Y(z.y_max) + 4.5} fontSize="3.4" fill="#fca5a5" textAnchor="end">night-restricted</text>
            )}
          </g>
        )
      })}
      {path.length > 1 && (
        <polyline points={path.map((f) => `${X(f.pos!.x!)},${Y(f.pos!.y!)}`).join(' ')} fill="none"
          stroke="#38bdf8" strokeOpacity="0.45" strokeWidth="0.8" strokeDasharray="2 1.5" />
      )}
      {path.map((f) => (
        <circle key={f.frame_id} cx={X(f.pos!.x!)} cy={Y(f.pos!.y!)} r="1.6" fill="#38bdf8" fillOpacity="0.5"
          className="cursor-pointer" onClick={() => onPick(f)}><title>{f.ts.slice(11, 16)} {f.zone_name}</title></circle>
      ))}
      {[...pins.values()].map(({ a, x, y }) => (
        <g key={a.id} transform={`translate(${X(x)},${Y(y)})`}>
          <path d="M0,0 C-4,-5 -4,-9 0,-9 C4,-9 4,-5 0,0 Z" fill={SEV_COLOR[a.severity]} stroke="#0a0e13" strokeWidth="0.8" />
          <circle cx="0" cy="-6" r="1.4" fill="#0a0e13" />
          <title>{a.severity}: {a.message}</title>
        </g>
      ))}
      {cur && cur.x != null && cur.y != null && (
        <g>
          {cur.vx != null && cur.vy != null && (
            <>
              <line x1={X(cur.x)} y1={Y(cur.y)} x2={X(cur.vx)} y2={Y(cur.vy)} stroke="#38bdf8" strokeWidth="0.7" strokeDasharray="1.5 1" />
              <circle cx={X(cur.vx)} cy={Y(cur.vy)} r="6" fill="#38bdf8" fillOpacity="0.15" stroke="#38bdf8" strokeOpacity="0.7" strokeWidth="0.6" />
            </>
          )}
          <circle cx={X(cur.x)} cy={Y(cur.y)} r="3" fill="#38bdf8" className="pulse-ring" />
          <g transform={`translate(${X(cur.x)},${Y(cur.y)}) rotate(${current?.telemetry?.heading ?? 0})`}>
            <path d="M0,-4.5 L3.2,3.5 L0,1.8 L-3.2,3.5 Z" fill="#e0f2fe" stroke="#0369a1" strokeWidth="0.6" />
          </g>
        </g>
      )}
      <g transform={`translate(${X(meta.site.dock[0])},${Y(meta.site.dock[1])})`}>
        <rect x="-3" y="-3" width="6" height="6" fill="none" stroke="#34d399" strokeWidth="0.8" />
        <text y="8" fontSize="3.6" fill="#34d399" textAnchor="middle">dock</text>
      </g>
      <g transform={`translate(${W - 8},${10})`}>
        <path d="M0,-5 L2,1 L0,0 L-2,1 Z" fill="#64748b" />
        <text y="6" fontSize="4" fill="#64748b" textAnchor="middle">N</text>
      </g>
    </svg>
  )
}
