import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Activity, Bell, Bot, Database, FlaskConical, Map as MapIcon, Network, Pause, Play, Radio, ScrollText, Syringe, Users } from 'lucide-react'
import type { Alert, Entity, EventRow, FrameResult, FrameRow, Meta, Run, Summary } from './api'
import { SEV_ORDER, api, hhmm, resultToRow } from './api'
import AlertsPanel from './components/AlertsPanel'
import AskAgent from './components/AskAgent'
import EntitiesTab from './components/EntitiesTab'
import EvalTab from './components/EvalTab'
import EventLog from './components/EventLog'
import FrameDrawer from './components/FrameDrawer'
import FrameExplorer from './components/FrameExplorer'
import HowItWorks from './components/HowItWorks'
import Injector from './components/Injector'
import LiveFeed from './components/LiveFeed'
import PropertyMap from './components/PropertyMap'
import SummaryCard from './components/SummaryCard'
import { Button, Card, Empty, Pill, select } from './components/ui'

type Tab = 'ops' | 'index' | 'entities' | 'agent' | 'eval' | 'how'
const TABS: { id: Tab; label: string; icon: React.ReactNode }[] = [
  { id: 'ops', label: 'Operations', icon: <Activity size={14} /> },
  { id: 'index', label: 'Frame Index', icon: <Database size={14} /> },
  { id: 'entities', label: 'Entities', icon: <Users size={14} /> },
  { id: 'agent', label: 'Ask the Agent', icon: <Bot size={14} /> },
  { id: 'eval', label: 'Evaluation', icon: <FlaskConical size={14} /> },
  { id: 'how', label: 'How it works', icon: <Network size={14} /> },
]

function mergeAlerts(prev: Alert[], incoming: Alert[]): Alert[] {
  if (!incoming.length) return prev
  const m = new Map(prev.map((a) => [a.id, a]))
  incoming.forEach((a) => m.set(a.id, a))
  return [...m.values()]
}

export default function App() {
  const [meta, setMeta] = useState<Meta | null>(null)
  const [runs, setRuns] = useState<Run[]>([])
  const [runId, setRunId] = useState<string>('')
  const [frames, setFrames] = useState<FrameRow[]>([])
  const [alerts, setAlerts] = useState<Alert[]>([])
  const [entities, setEntities] = useState<Entity[]>([])
  const [events, setEvents] = useState<EventRow[]>([])
  const [summary, setSummary] = useState<Summary>()
  const [sumLoading, setSumLoading] = useState(false)
  const [currentId, setCurrentId] = useState<number | null>(null)
  const [drawer, setDrawer] = useState<FrameRow | null>(null)
  const [tab, setTab] = useState<Tab>('ops')
  const [speed, setSpeed] = useState(4)
  const [clock, setClock] = useState(new Date())
  const [error, setError] = useState('')
  const entTimer = useRef<number | undefined>(undefined)
  const evId = useRef(-1)

  const run = runs.find((r) => r.id === runId)
  const live = run?.status === 'running' || run?.status === 'paused'

  useEffect(() => { const t = setInterval(() => setClock(new Date()), 1000); return () => clearInterval(t) }, [])
  useEffect(() => {
    Promise.all([api.meta(), api.runs()]).then(([m, r]) => { setMeta(m); setRuns(r); setRunId(m.default_run) })
      .catch((e) => setError(`Backend unreachable: ${e}`))
  }, [])

  const refreshRuns = useCallback(() => api.runs().then(setRuns).catch(() => {}), [])
  const loadSummary = useCallback((id: string) => {
    setSumLoading(true)
    api.summary(id).then(setSummary).catch(() => {}).finally(() => setSumLoading(false))
  }, [])

  const loadRun = useCallback(async (id: string) => {
    const [f, a, e, ev] = await Promise.all([api.frames(id), api.alerts(id), api.entities(id), api.events(id)])
    setFrames(f); setAlerts(a); setEntities(e); setEvents(ev)
    // Open on the most serious incident rather than the last (usually quiet) frame.
    const top = [...a].sort((x, y) => SEV_ORDER.indexOf(y.severity) - SEV_ORDER.indexOf(x.severity))[0]
    setCurrentId(top ? top.frame_ids[top.frame_ids.length - 1] : f.length ? f[f.length - 1].frame_id : null)
    loadSummary(id)
  }, [loadSummary])

  useEffect(() => {
    if (!runId) return
    setSummary(undefined)
    loadRun(runId).catch((e) => setError(String(e)))
  }, [runId, loadRun])

  // Live stream for replays.
  useEffect(() => {
    if (!runId || !live) return
    const es = new EventSource(`/api/runs/${runId}/stream`)
    es.addEventListener('frame', (msg) => {
      const r = JSON.parse((msg as MessageEvent).data) as FrameResult
      const row = resultToRow(r)
      setFrames((prev) => (prev.some((f) => f.frame_id === row.frame_id) ? prev : [...prev, row]))
      setCurrentId(row.frame_id)
      setAlerts((prev) => mergeAlerts(prev, [...r.new_alerts, ...r.updated_alerts]))
      const add: EventRow[] = [
        ...r.logs.map((m) => ({ id: evId.current--, ts: r.ts, frame_id: r.frame_id, kind: 'log', message: m, zone: r.zone.zone_id })),
        ...r.new_alerts.map((a) => ({ id: evId.current--, ts: r.ts, frame_id: r.frame_id, kind: 'alert', message: a.message, zone: r.zone.zone_id, severity: a.severity })),
        ...r.warnings.map((w) => ({ id: evId.current--, ts: r.ts, frame_id: r.frame_id, kind: 'warning', message: w, zone: r.zone.zone_id })),
      ]
      if (add.length) setEvents((prev) => [...prev, ...add])
      setRuns((prev) => prev.map((x) => (x.id === runId ? { ...x, frames_done: x.frames_done + 1 } : x)))
      if (r.frame_id % 8 === 0 || r.new_alerts.length) loadSummary(runId)
      window.clearTimeout(entTimer.current)
      entTimer.current = window.setTimeout(() => api.entities(runId).then(setEntities).catch(() => {}), 800)
    })
    es.addEventListener('status', (msg) => {
      const st = JSON.parse((msg as MessageEvent).data) as Run
      setRuns((prev) => prev.map((x) => (x.id === st.id ? { ...x, ...st } : x)))
      if (st.status === 'completed') { loadRun(runId); refreshRuns() }
    })
    return () => es.close()
  }, [runId, live, loadRun, refreshRuns, loadSummary])

  const current = useMemo(() => frames.find((f) => f.frame_id === currentId) ?? frames[frames.length - 1], [frames, currentId])
  const openFrame = useCallback((id: number) => {
    const f = frames.find((x) => x.frame_id === id)
    if (f) setDrawer(f)
    else api.frame(runId, id).then(setDrawer).catch(() => {})
  }, [frames, runId])

  async function startReplay() {
    if (!run) return
    const r = await api.startRun(run.source === 'live' ? 'scenario:night_intruder' : run.source, speed)
    setRuns((prev) => [...prev, r]); setRunId(r.id); setTab('ops')
  }
  async function togglePause() {
    if (!run) return
    const r = await api.control(run.id, run.status === 'paused' ? 'resume' : 'pause')
    setRuns((prev) => prev.map((x) => (x.id === r.id ? r : x)))
  }
  async function changeSpeed(v: number) {
    setSpeed(v)
    if (run && live) { const r = await api.control(run.id, 'speed', v); setRuns((p) => p.map((x) => (x.id === r.id ? r : x))) }
  }
  function onInjected(r: FrameResult & { run_id: string }) {
    if (r.run_id !== runId) { refreshRuns().then(() => setRunId(r.run_id)); return }
    const row = resultToRow(r)
    setFrames((p) => [...p, row]); setCurrentId(row.frame_id)
    setAlerts((p) => mergeAlerts(p, [...r.new_alerts, ...r.updated_alerts]))
    api.events(runId).then(setEvents).catch(() => {})
    api.entities(runId).then(setEntities).catch(() => {})
    loadSummary(runId)
  }
  async function ack(a: Alert) {
    const r = await api.ack(runId, a.id)
    setAlerts((p) => mergeAlerts(p, [r]))
  }

  if (error && !meta) return <div className="h-full flex items-center justify-center text-red-300 p-8 text-center">{error}</div>
  if (!meta) return <div className="h-full flex items-center justify-center text-dim">Booting agent… (seeding scenarios)</div>

  const seeded = runs.filter((r) => r.id.startsWith('seed-'))
  const others = runs.filter((r) => !r.id.startsWith('seed-'))
  const openAlerts = alerts.filter((a) => a.status === 'open').length

  return (
    <div className="min-h-full flex flex-col">
      {/* ---------------- header */}
      <header className="sticky top-0 z-30 bg-bg/95 backdrop-blur border-b border-line">
        <div className="flex items-center gap-3 px-5 h-14">
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded-lg bg-accent/15 border border-accent/40 flex items-center justify-center"><Radio size={16} className="text-accent" /></div>
            <div className="leading-tight">
              <div className="font-semibold text-[14px]">Drone Security Analyst</div>
              <div className="text-[11px] text-faint">{meta.site.name} · {meta.site.site_id} · Dock-1</div>
            </div>
          </div>
          <div className="h-8 w-px bg-line mx-1" />
          <select className={`${select} max-w-72`} value={runId} onChange={(e) => setRunId(e.target.value)} aria-label="Run">
            <optgroup label="Processed days (seeded)">
              {seeded.map((r) => <option key={r.id} value={r.id}>{r.title}{r.kind === 'video' ? ' 🎥' : ''}</option>)}
            </optgroup>
            {others.length > 0 && <optgroup label="Live replays & injections">
              {others.map((r) => <option key={r.id} value={r.id}>{r.title} · {r.id} ({r.status})</option>)}
            </optgroup>}
          </select>
          <Button variant="primary" onClick={startReplay} title="Replay this source frame by frame through the agent">
            <Play size={13} /> Replay live
          </Button>
          {live && <Button onClick={togglePause}>{run?.status === 'paused' ? <><Play size={13} /> Resume</> : <><Pause size={13} /> Pause</>}</Button>}
          <select className={select} value={speed} onChange={(e) => changeSpeed(+e.target.value)} aria-label="Speed">
            {[1, 2, 4, 8, 16].map((s) => <option key={s} value={s}>{s}× speed</option>)}
          </select>
          {live && run && (
            <div className="flex items-center gap-2 text-[12px] text-dim">
              <div className="w-28 h-1.5 rounded bg-panel2 overflow-hidden"><div className="h-full bg-accent transition-all" style={{ width: `${(run.frames_done / Math.max(1, run.frames_total)) * 100}%` }} /></div>
              {run.frames_done}/{run.frames_total}
            </div>
          )}
          <div className="ml-auto flex items-center gap-3">
            {openAlerts > 0 && <Pill tone="warn"><Bell size={11} /> {openAlerts} open</Pill>}
            <Pill tone={meta.mode === 'llm' ? 'accent' : 'default'} title={meta.mode === 'llm' ? `${meta.provider} · ${meta.model}` : 'No API key: rules + templates, fully functional'}>
              ● {meta.mode === 'llm' ? `LLM mode · ${meta.model}` : 'Offline mode'}
            </Pill>
            <div className="text-right leading-tight font-mono">
              <div className="text-[13px]">{current ? hhmm(current.ts) : '--:--'} <span className="text-faint text-[10px]">sim</span></div>
              <div className="text-[10px] text-faint">{clock.toLocaleTimeString()}</div>
            </div>
          </div>
        </div>
        <nav className="flex gap-1 px-4">
          {TABS.map((t) => (
            <button key={t.id} onClick={() => setTab(t.id)}
              className={`flex items-center gap-1.5 px-3 h-9 text-[13px] border-b-2 -mb-px ${tab === t.id ? 'border-accent text-ink' : 'border-transparent text-dim hover:text-ink'}`}>
              {t.icon}{t.label}
              {t.id === 'entities' && <span className="text-[10px] text-faint">{entities.filter((e) => e.type === 'person' || e.type === 'vehicle').length}</span>}
            </button>
          ))}
        </nav>
      </header>

      {run?.description && tab === 'ops' && (
        <div className="px-5 pt-3 text-[12.5px] text-dim"><b className="text-ink">{run.title}:</b> {run.description}</div>
      )}

      {/* ---------------- body */}
      <main className="flex-1 p-5 pt-3">
        {tab === 'ops' && (
          <div className="grid grid-cols-12 gap-4">
            <Card className="col-span-12"><SummaryCard summary={summary} loading={sumLoading} onRefresh={() => loadSummary(runId)} /></Card>
            <Card className="col-span-12 lg:col-span-6 xl:col-span-4" title="Live feed" icon={<Radio size={14} />}
              right={current && <span className="text-[11px] text-faint font-mono">#{current.frame_id} / {frames.length}</span>}>
              <LiveFeed frame={current} live={!!live} />
            </Card>
            <Card className="col-span-12 lg:col-span-6 xl:col-span-4" title="Property map" icon={<MapIcon size={14} />}
              right={current && <span className="text-[11px] text-dim">viewing <b className="text-ink">{current.zone_name}</b></span>}>
              <div className="p-2 h-[380px]"><PropertyMap meta={meta} frames={frames} current={current} alerts={alerts} onPick={(f) => setCurrentId(f.frame_id)} /></div>
            </Card>
            <Card className="col-span-12 xl:col-span-4 h-[460px]" title={`Alerts · ${alerts.length}`} icon={<Bell size={14} />} bodyClass="overflow-y-auto">
              <AlertsPanel alerts={alerts} onAck={ack} onFrame={openFrame} />
            </Card>
            <Card className="col-span-12 xl:col-span-7 h-[420px]" title="Event log" icon={<ScrollText size={14} />}>
              <EventLog events={events} onFrame={openFrame} />
            </Card>
            <Card className="col-span-12 xl:col-span-5 h-[420px]" title="Scenario injector · push a live frame" icon={<Syringe size={14} />} bodyClass="overflow-y-auto">
              {live ? <Empty>Pause-free injection works on completed runs. Wait for the replay to finish, or pick a processed day.</Empty>
                : <Injector meta={meta} runId={runId} onResult={onInjected} />}
            </Card>
          </div>
        )}
        {tab === 'index' && (
          <Card className="h-[calc(100vh-130px)]" title={`Frame index · ${run?.title ?? ''}`} icon={<Database size={14} />}>
            <FrameExplorer meta={meta} runId={runId} frames={frames} onOpen={setDrawer} />
          </Card>
        )}
        {tab === 'entities' && <div className="h-[calc(100vh-130px)]"><EntitiesTab runId={runId} entities={entities} alerts={alerts} onFrame={openFrame} /></div>}
        {tab === 'agent' && (
          <div className="grid grid-cols-12 gap-4 h-[calc(100vh-130px)]">
            <Card className="col-span-12 lg:col-span-8" title="Ask the agent" icon={<Bot size={14} />}>
              <AskAgent runId={runId} runTitle={run?.title ?? ''} onFrame={openFrame} />
            </Card>
            <Card className="col-span-12 lg:col-span-4" title="Context the agent keeps" bodyClass="overflow-y-auto p-3 text-[12px] space-y-3">
              <div>
                <div className="text-[11px] uppercase tracking-wider text-faint mb-1">Rolling window (last frames)</div>
                <ul className="font-mono text-[11.5px] text-dim space-y-0.5">{summary?.context.recent.map((l, i) => <li key={i}>{l}</li>)}</ul>
              </div>
              <div>
                <div className="text-[11px] uppercase tracking-wider text-faint mb-1">Hourly digests (long-term)</div>
                <ul className="text-[11.5px] text-dim space-y-1">{summary?.context.hours.filter((h) => !h.includes('saw nothing.')).map((l, i) => <li key={i}>{l}</li>)}</ul>
              </div>
            </Card>
          </div>
        )}
        {tab === 'eval' && <EvalTab />}
        {tab === 'how' && <HowItWorks meta={meta} />}
      </main>
      {drawer && <FrameDrawer runId={runId} frame={drawer} onClose={() => setDrawer(null)} />}
    </div>
  )
}
