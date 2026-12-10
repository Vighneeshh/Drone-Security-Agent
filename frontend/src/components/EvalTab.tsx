import { useEffect, useState } from 'react'
import type { EvalReport } from '../api'
import { api } from '../api'
import { Card, Empty, Pill } from './ui'

const pct = (x?: number | null) => (x == null ? '—' : `${Math.round(x * 1000) / 10}%`)

function Metric({ label, off, llm }: { label: string; off?: string; llm?: string }) {
  return (
    <tr className="border-b border-line/50">
      <td className="px-3 py-1.5 text-dim">{label}</td>
      <td className="px-3 py-1.5 font-mono tabular-nums">{off ?? '—'}</td>
      <td className="px-3 py-1.5 font-mono tabular-nums text-accent">{llm ?? '—'}</td>
    </tr>
  )
}

/** Evaluation results (scripts/run_eval.py) for Offline vs LLM mode, plus the rule file. */
export default function EvalTab() {
  const [rep, setRep] = useState<Record<string, EvalReport> | null>(null)
  const [rules, setRules] = useState('')
  useEffect(() => { api.evaluation().then(setRep).catch(() => setRep({})); api.rules().then((r) => setRules(r.yaml)).catch(() => {}) }, [])
  if (!rep) return <Empty>Loading evaluation…</Empty>
  const off = rep.offline, llm = rep.llm
  if (!off && !llm) return <Empty>No evaluation report yet. Run scripts/run_eval.py.</Empty>
  const scen = (off ?? llm)!.scenarios.map((s) => s.scenario)
  const rulesList = [...new Set([...Object.keys(off?.per_rule ?? {}), ...Object.keys(llm?.per_rule ?? {})])].sort()
  return (
    <div className="grid grid-cols-12 gap-4">
      <Card className="col-span-12 lg:col-span-5" title="Overall · alerts vs ground truth">
        <table className="w-full text-[13px]">
          <thead className="text-[11px] uppercase text-faint"><tr className="border-b border-line">
            <th className="text-left px-3 py-2 font-medium">Metric</th><th className="text-left px-3 py-2 font-medium">Offline</th>
            <th className="text-left px-3 py-2 font-medium">LLM</th></tr></thead>
          <tbody>
            <Metric label="Precision" off={pct(off?.overall.precision)} llm={pct(llm?.overall.precision)} />
            <Metric label="Recall" off={pct(off?.overall.recall)} llm={pct(llm?.overall.recall)} />
            <Metric label="F1" off={pct(off?.overall.f1)} llm={pct(llm?.overall.f1)} />
            <Metric label="Peak-severity accuracy" off={pct(off?.severity_accuracy)} llm={pct(llm?.severity_accuracy)} />
            <Metric label="Entity / visit-count accuracy" off={pct(off?.entity_accuracy)} llm={pct(llm?.entity_accuracy)} />
            <Metric label="Zone fusion accuracy (telemetry → zone)" off={pct(off?.zone_accuracy)} llm={pct(llm?.zone_accuracy)} />
            <Metric label="Raw rule triggers → alerts shown" off={off && `${off.dedup.raw_triggers} → ${off.dedup.alerts}`} llm={llm && `${llm.dedup.raw_triggers} → ${llm.dedup.alerts}`} />
            <Metric label="Frames sent to LLM" off={off && `0 / ${off.frames}`} llm={llm && `${llm.llm_frames} / ${llm.frames} (${pct(llm.llm_frames / llm.frames)})`} />
            <Metric label="Mean latency per frame" off={off && `${off.latency_ms_mean} ms`} llm={llm && `${llm.latency_ms_mean} ms`} />
          </tbody>
        </table>
        <p className="text-[11.5px] text-faint px-3 py-2">A raised alert matches ground truth when rule, zone and time (±10 min) agree, one-to-one.
          “holdout_paraphrase” was written after the rules were frozen and never tuned on.</p>
      </Card>
      <Card className="col-span-12 lg:col-span-7" title="Per scenario · F1 (P / R)">
        <table className="w-full text-[13px]">
          <thead className="text-[11px] uppercase text-faint"><tr className="border-b border-line">
            <th className="text-left px-3 py-2 font-medium">Scenario</th><th className="text-left px-3 py-2 font-medium">Expected</th>
            <th className="text-left px-3 py-2 font-medium">Offline</th><th className="text-left px-3 py-2 font-medium">LLM</th></tr></thead>
          <tbody>
            {scen.map((name) => {
              const a = off?.scenarios.find((s) => s.scenario === name), b = llm?.scenarios.find((s) => s.scenario === name)
              const cell = (s?: typeof a) => s ? `${pct(s.metrics.f1)} (${pct(s.metrics.precision)} / ${pct(s.metrics.recall)})` : '—'
              return (
                <tr key={name} className="border-b border-line/50">
                  <td className="px-3 py-1.5">{name}{name.startsWith('holdout') && <Pill tone="warn">held-out</Pill>}</td>
                  <td className="px-3 py-1.5 font-mono">{a?.expected ?? b?.expected}</td>
                  <td className="px-3 py-1.5 font-mono">{cell(a)}</td>
                  <td className="px-3 py-1.5 font-mono text-accent">{cell(b)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
        {[['Offline', off], ['LLM', llm]].map(([label, r]) => {
          const rr = r as EvalReport | undefined
          const misses = rr?.scenarios.flatMap((s) => s.missed.map((m) => `${s.scenario}: missed ${m.rule_id} @ ${m.zone ?? 'drone'} ${m.ts.slice(11, 16)}`)) ?? []
          const fps = rr?.scenarios.flatMap((s) => s.false_positives.map((f) => `${s.scenario}: extra ${f.rule_id} @ ${f.zone} ${f.ts.slice(11, 16)}`)) ?? []
          if (!rr || (!misses.length && !fps.length)) return null
          return (
            <div key={label as string} className="px-3 py-2 text-[11.5px] border-t border-line">
              <div className="text-faint uppercase tracking-wider mb-1">{label as string} errors</div>
              {[...misses, ...fps].map((t, i) => <div key={i} className="font-mono text-dim">{t}</div>)}
            </div>
          )
        })}
      </Card>
      <Card className="col-span-12 lg:col-span-5" title="Per alert type · F1">
        <table className="w-full text-[13px]">
          <tbody>
            {rulesList.map((r) => (
              <tr key={r} className="border-b border-line/50">
                <td className="px-3 py-1.5 font-mono text-[12px]">{r}</td>
                <td className="px-3 py-1.5 font-mono">{pct(off?.per_rule[r]?.f1)}</td>
                <td className="px-3 py-1.5 font-mono text-accent">{pct(llm?.per_rule[r]?.f1)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      <Card className="col-span-12 lg:col-span-7" title="rules.yaml · Layer-1 rules (AI-drafted, human-tuned)" bodyClass="overflow-auto max-h-[480px]">
        <pre className="text-[11.5px] font-mono p-3 text-dim whitespace-pre">{rules}</pre>
      </Card>
    </div>
  )
}
