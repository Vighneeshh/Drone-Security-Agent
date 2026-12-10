import { useEffect, useRef, useState } from 'react'
import { Bot, Send, User, Wrench } from 'lucide-react'
import type { Answer } from '../api'
import { api, hhmm } from '../api'
import { Button, Pill, input } from './ui'

const SUGGESTED = [
  'What objects were in the video?',
  'Show all truck events',
  'Anything unusual last night?',
  'How many times did the blue F150 enter?',
  'Was anyone near the garage at night?',
  'Summarize the video',
]

interface Msg { role: 'user' | 'agent'; text: string; ans?: Answer }

function renderAnswer(text: string, onFrame: (id: number) => void) {
  // Turn [#42] citations into clickable chips.
  return text.split(/(\[#\d+\])/g).map((part, i) => {
    const m = part.match(/\[#(\d+)\]/)
    return m ? (
      <button key={i} onClick={() => onFrame(+m[1])} className="mx-0.5 px-1 rounded bg-accent/15 text-accent font-mono text-[11px] hover:bg-accent/25">#{m[1]}</button>
    ) : <span key={i}>{part}</span>
  })
}

/** Follow-up Q&A over the indexed video, with clickable frame citations. */
export default function AskAgent({ runId, runTitle, onFrame, compact = false }: {
  runId: string; runTitle: string; onFrame: (id: number) => void; compact?: boolean
}) {
  const [msgs, setMsgs] = useState<Msg[]>([])
  const [q, setQ] = useState('')
  const [busy, setBusy] = useState(false)
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => { setMsgs([]) }, [runId])
  useEffect(() => { end.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }) }, [msgs, busy])

  async function ask(question: string) {
    if (!question.trim() || busy) return
    setMsgs((m) => [...m, { role: 'user', text: question }]); setQ(''); setBusy(true)
    try {
      const ans = await api.ask(runId, question)
      setMsgs((m) => [...m, { role: 'agent', text: ans.answer, ans }])
    } catch (e) {
      setMsgs((m) => [...m, { role: 'agent', text: `Sorry, that failed: ${String(e).slice(0, 120)}` }])
    } finally { setBusy(false) }
  }

  return (
    <div className="flex flex-col h-full min-h-0">
      <div className="flex-1 overflow-y-auto p-4 space-y-3">
        {msgs.length === 0 && (
          <div className="text-center py-6">
            <Bot className="mx-auto text-accent mb-2" />
            <p className="text-dim text-[13px]">Ask about <b className="text-ink">{runTitle}</b>. Answers come from the frame index, alerts and entity memory, with cited frames.</p>
            <div className="flex flex-wrap justify-center gap-1.5 mt-4">
              {SUGGESTED.slice(0, compact ? 4 : 6).map((s) => (
                <button key={s} onClick={() => ask(s)} className="px-2.5 py-1 rounded-full border border-line bg-panel2 text-[12px] text-dim hover:text-ink hover:border-accent/50">{s}</button>
              ))}
            </div>
          </div>
        )}
        {msgs.map((m, i) => (
          <div key={i} className={`flex gap-2.5 ${m.role === 'user' ? 'justify-end' : ''}`}>
            {m.role === 'agent' && <div className="w-7 h-7 rounded-full bg-accent/15 text-accent flex items-center justify-center shrink-0"><Bot size={15} /></div>}
            <div className={`max-w-[85%] rounded-xl px-3 py-2 text-[13px] leading-relaxed ${m.role === 'user' ? 'bg-accent/15 text-ink' : 'bg-panel2 border border-line'}`}>
              <div className="whitespace-pre-wrap">{m.role === 'agent' ? renderAnswer(m.text, onFrame) : m.text}</div>
              {m.ans && (
                <div className="mt-2 pt-2 border-t border-line space-y-1.5">
                  <div className="flex flex-wrap gap-1 items-center">
                    <Pill tone={m.ans.mode === 'llm' ? 'accent' : 'default'}>{m.ans.mode === 'llm' ? 'LLM agent' : 'offline agent'}</Pill>
                    {m.ans.tool_calls.map((t, j) => <Pill key={j}><Wrench size={10} /> {t.tool}</Pill>)}
                  </div>
                  {m.ans.citations.length > 0 && (
                    <div className="flex flex-wrap gap-1">
                      {m.ans.citations.slice(0, 10).map((c) => (
                        <button key={c.frame_id} onClick={() => onFrame(c.frame_id)} title={c.description}
                          className="px-1.5 py-0.5 rounded border border-line text-[11px] font-mono text-dim hover:border-accent/60 hover:text-ink">
                          #{c.frame_id} {hhmm(c.ts)} {c.zone}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
            {m.role === 'user' && <div className="w-7 h-7 rounded-full bg-white/5 flex items-center justify-center shrink-0"><User size={14} /></div>}
          </div>
        ))}
        {busy && <div className="text-faint text-[12px] pl-10 animate-pulse">Agent is thinking and calling tools…</div>}
        <div ref={end} />
      </div>
      <form className="p-3 border-t border-line flex gap-2" onSubmit={(e) => { e.preventDefault(); ask(q) }}>
        <input className={`${input} flex-1`} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask a follow-up question…" />
        <Button type="submit" variant="primary" disabled={busy || !q.trim()}><Send size={13} /> Ask</Button>
      </form>
    </div>
  )
}
