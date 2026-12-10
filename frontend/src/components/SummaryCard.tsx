import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { RefreshCw, Sparkles } from 'lucide-react'
import type { Summary } from '../api'
import { SEV_ORDER } from '../api'
import { Button, Pill, SevBadge, Stat } from './ui'

// Validated categorical pair (dataviz palette, dark steps) on the panel surface.
const C_OBJECTS = '#338ced'
const C_ALERTS = '#e76624'

/** One-sentence AI summary + KPIs + activity timeline across the whole day. */
export default function SummaryCard({ summary, loading, onRefresh }: { summary?: Summary; loading: boolean; onRefresh: () => void }) {
  const s = summary?.stats
  const sev = s?.alerts_by_severity ?? {}
  const totalAlerts = Object.values(sev).reduce((a, b) => a + b, 0)
  const ents = s?.entities_by_type ?? {}
  const src = s?.perception_sources ?? {}
  return (
    <div className="grid grid-cols-12 gap-4 p-4">
      <div className="col-span-12 lg:col-span-5 flex flex-col gap-3 min-w-0">
        <div className="flex items-center gap-2">
          <Sparkles size={15} className="text-accent" />
          <span className="text-[11px] uppercase tracking-wider text-faint">Video summary</span>
          {summary && <Pill tone={summary.mode === 'llm' ? 'accent' : 'default'}>{summary.mode === 'llm' ? 'LLM' : 'template'}</Pill>}
          <Button variant="ghost" className="ml-auto h-7 px-2" onClick={onRefresh} title="Regenerate summary">
            <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
          </Button>
        </div>
        <p className="text-[15px] leading-snug font-medium text-ink min-h-12">
          {summary ? summary.one_sentence : <span className="text-faint">Summarising…</span>}
        </p>
        {summary?.detailed && <p className="text-[12.5px] text-dim leading-relaxed line-clamp-4" title={summary.detailed}>{summary.detailed}</p>}
      </div>
      <div className="col-span-12 lg:col-span-3 grid grid-cols-2 gap-2 content-start">
        <Stat label="Frames indexed" value={s?.frames ?? '—'} sub={Object.entries(src).map(([k, v]) => `${v} ${k}`).join(' · ')} />
        <Stat label="Entities" value={Object.values(ents).reduce((a, b) => a + b, 0) || '—'}
          sub={`${ents.person ?? 0} people · ${ents.vehicle ?? 0} vehicles`} />
        <div className="col-span-2 px-3 py-2 rounded-lg bg-panel2 border border-line">
          <div className="text-[11px] uppercase tracking-wider text-faint mb-1.5">Alerts by severity · {totalAlerts}</div>
          <div className="flex flex-wrap gap-1.5">
            {[...SEV_ORDER].reverse().map((k) => (
              <span key={k} className="inline-flex items-center gap-1"><SevBadge s={k} /><span className="text-[13px] tabular-nums font-semibold">{sev[k] ?? 0}</span></span>
            ))}
          </div>
        </div>
      </div>
      <div className="col-span-12 lg:col-span-4 min-w-0">
        <div className="text-[11px] uppercase tracking-wider text-faint mb-1">Activity per hour (06:00 → 06:00)</div>
        <div className="h-36">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={summary?.timeline ?? []} barGap={2} margin={{ top: 4, right: 4, left: -22, bottom: 0 }}>
              <CartesianGrid vertical={false} stroke="#1f2a36" />
              <XAxis dataKey="hour" tick={{ fill: '#8b98a8', fontSize: 10 }} tickLine={false} axisLine={{ stroke: '#1f2a36' }} interval={2} />
              <YAxis allowDecimals={false} tick={{ fill: '#8b98a8', fontSize: 10 }} tickLine={false} axisLine={false} />
              <Tooltip cursor={{ fill: 'rgba(255,255,255,0.04)' }}
                contentStyle={{ background: '#141b24', border: '1px solid #1f2a36', borderRadius: 8, fontSize: 12, color: '#e6edf3' }}
                labelFormatter={(h) => `${h}:00–${h}:59`} />
              <Legend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 11, color: '#8b98a8' }} />
              <Bar dataKey="objects" name="objects detected" fill={C_OBJECTS} radius={[4, 4, 0, 0]} maxBarSize={10} />
              <Bar dataKey="alerts" name="alerts raised" fill={C_ALERTS} radius={[4, 4, 0, 0]} maxBarSize={10} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>
    </div>
  )
}
