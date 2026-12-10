import { useState } from 'react'
import { Send } from 'lucide-react'
import type { FrameResult, Meta } from '../api'
import { api } from '../api'
import { Button, SevBadge, input, select } from './ui'

const PRESETS = [
  { label: 'Intruder climbs fence', d: 'person in black balaclava climbing the perimeter fence', zone: 'perimeter', time: '01:30' },
  { label: 'Smoke at generator', d: 'thick smoke and flames coming from the generator shed', zone: 'generator', time: '15:10' },
  { label: 'Van at 3 am', d: 'white van with no number plates idling at the main gate', zone: 'main_gate', time: '03:05' },
  { label: 'Battery critical', d: 'roof clear', zone: 'roof', time: '14:00', battery: 12 },
  { label: 'Courier (normal)', d: 'courier in brown uniform carrying a package at the main gate', zone: 'main_gate', time: '11:00' },
]

/** Push a custom frame + telemetry into the live run, to demo dynamic input. */
export default function Injector({ meta, runId, onResult }: { meta: Meta; runId?: string; onResult: (r: FrameResult & { run_id: string }) => void }) {
  const [desc, setDesc] = useState(PRESETS[0].d)
  const [zone, setZone] = useState(PRESETS[0].zone)
  const [time, setTime] = useState(PRESETS[0].time)
  const [battery, setBattery] = useState(80)
  const [wind, setWind] = useState(3)
  const [alt, setAlt] = useState(40)
  const [busy, setBusy] = useState(false)
  const [last, setLast] = useState<FrameResult | null>(null)
  const [err, setErr] = useState('')

  async function send() {
    setBusy(true); setErr('')
    try {
      const day = time < '06:00' ? '2026-12-10' : '2026-12-09'
      const r = await api.inject({ run_id: runId, description: desc, zone, ts: `${day}T${time}:00`,
        telemetry: { battery_pct: battery, wind_mps: wind, alt_m: alt } })
      setLast(r); onResult(r)
    } catch (e) { setErr(String(e).slice(0, 160)) } finally { setBusy(false) }
  }
  const zones = meta.zones.filter((z) => !z.default)
  return (
    <div className="p-3 space-y-2.5 text-[13px]">
      <div className="flex flex-wrap gap-1.5">
        {PRESETS.map((p) => (
          <button key={p.label} onClick={() => { setDesc(p.d); setZone(p.zone); setTime(p.time); setBattery(p.battery ?? 80) }}
            className="px-2 py-0.5 rounded-md border border-line bg-panel2 text-[11.5px] text-dim hover:text-ink hover:border-accent/50">{p.label}</button>
        ))}
      </div>
      <textarea className={`${input} w-full h-14 py-2 resize-none`} value={desc} onChange={(e) => setDesc(e.target.value)}
        placeholder="Frame description, e.g. 'person in red jacket at the garage door'" />
      <div className="grid grid-cols-5 gap-2 items-end">
        <label className="col-span-2 text-[11px] text-faint">Zone (drives telemetry)
          <select className={`${select} w-full mt-0.5`} value={zone} onChange={(e) => setZone(e.target.value)}>
            {zones.map((z) => <option key={z.id} value={z.id}>{z.name}</option>)}
          </select>
        </label>
        <label className="text-[11px] text-faint">Time<input type="time" className={`${input} w-full mt-0.5 px-2`} value={time} onChange={(e) => setTime(e.target.value)} /></label>
        <label className="text-[11px] text-faint">Battery %<input type="number" className={`${input} w-full mt-0.5 px-2`} value={battery} onChange={(e) => setBattery(+e.target.value)} /></label>
        <label className="text-[11px] text-faint">Wind m/s<input type="number" step="0.5" className={`${input} w-full mt-0.5 px-2`} value={wind} onChange={(e) => setWind(+e.target.value)} /></label>
      </div>
      <div className="flex items-center gap-2">
        <label className="text-[11px] text-faint flex items-center gap-1">Alt m<input type="number" className={`${input} w-20 px-2`} value={alt} onChange={(e) => setAlt(+e.target.value)} /></label>
        <Button variant="primary" className="ml-auto" onClick={send} disabled={busy || !desc.trim()}>
          <Send size={13} /> {busy ? 'Processing…' : 'Inject frame'}
        </Button>
      </div>
      {err && <p className="text-[12px] text-red-300">{err}</p>}
      {last && (
        <div className="rounded-lg border border-line bg-panel2 p-2 space-y-1 text-[12px]">
          <div className="text-faint">Frame #{last.frame_id} → zone <b className="text-ink">{last.zone.zone_name}</b> via {last.zone.source} · {last.perception_source} · {last.latency_ms} ms</div>
          {last.logs.map((l, i) => <div key={i} className="font-mono text-[11.5px]">{l}</div>)}
          {last.new_alerts.map((a) => <div key={a.id} className="flex gap-1.5 items-start"><SevBadge s={a.severity} /><span>{a.message}</span></div>)}
          {last.new_alerts.length === 0 && last.updated_alerts.length === 0 && <div className="text-emerald-300">No alert: judged normal.</div>}
        </div>
      )}
    </div>
  )
}
