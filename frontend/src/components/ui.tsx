import type { ReactNode } from 'react'
import type { Severity } from '../api'

export function Card({ title, icon, right, children, className = '', bodyClass = '' }: {
  title?: ReactNode; icon?: ReactNode; right?: ReactNode; children: ReactNode; className?: string; bodyClass?: string
}) {
  return (
    <section className={`bg-panel border border-line rounded-xl flex flex-col min-h-0 ${className}`}>
      {title && (
        <header className="flex items-center gap-2 px-4 h-11 border-b border-line shrink-0">
          {icon && <span className="text-accent">{icon}</span>}
          <h2 className="text-[13px] font-semibold tracking-wide uppercase text-dim">{title}</h2>
          <div className="ml-auto flex items-center gap-2">{right}</div>
        </header>
      )}
      <div className={`flex-1 min-h-0 ${bodyClass}`}>{children}</div>
    </section>
  )
}

const SEV_STYLE: Record<Severity, string> = {
  CRITICAL: 'bg-sev-critical/15 text-[#ff8a8a] border-sev-critical/50',
  HIGH: 'bg-sev-high/15 text-sev-high border-sev-high/50',
  MEDIUM: 'bg-sev-medium/12 text-sev-medium border-sev-medium/40',
  LOW: 'bg-sev-low/15 text-[#7db7f5] border-sev-low/40',
  INFO: 'bg-white/5 text-dim border-line',
}
export const SEV_COLOR: Record<Severity, string> = {
  CRITICAL: '#dc3c3d', HIGH: '#f18a59', MEDIUM: '#fbb315', LOW: '#338ced', INFO: '#8b98a8',
}

export function SevBadge({ s }: { s: Severity }) {
  return (
    <span className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded border text-[10px] font-bold tracking-wider ${SEV_STYLE[s]}`}>
      <span className="w-1.5 h-1.5 rounded-full" style={{ background: SEV_COLOR[s] }} />{s}
    </span>
  )
}

export function Pill({ children, tone = 'default', title }: { children: ReactNode; tone?: 'default' | 'accent' | 'good' | 'warn'; title?: string }) {
  const t = {
    default: 'bg-white/5 text-dim border-line', accent: 'bg-accent/10 text-accent border-accent/30',
    good: 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30', warn: 'bg-amber-500/10 text-amber-300 border-amber-500/30',
  }[tone]
  return <span title={title} className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full border text-[11px] font-medium ${t}`}>{children}</span>
}

export function Button({ children, onClick, variant = 'default', disabled, title, className = '', type = 'button' }: {
  children: ReactNode; onClick?: () => void; variant?: 'default' | 'primary' | 'ghost'; disabled?: boolean; title?: string
  className?: string; type?: 'button' | 'submit'
}) {
  const v = {
    default: 'bg-panel2 border-line hover:border-accent/50 text-ink',
    primary: 'bg-accent/90 hover:bg-accent text-[#04121c] border-accent font-semibold',
    ghost: 'bg-transparent border-transparent hover:bg-white/5 text-dim hover:text-ink',
  }[variant]
  return (
    <button type={type} title={title} disabled={disabled} onClick={onClick}
      className={`inline-flex items-center justify-center gap-1.5 h-8 px-3 rounded-lg border text-[13px] transition disabled:opacity-40 disabled:cursor-not-allowed ${v} ${className}`}>
      {children}
    </button>
  )
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="h-full min-h-24 flex items-center justify-center text-faint text-sm px-6 text-center">{children}</div>
}

export function Stat({ label, value, sub }: { label: string; value: ReactNode; sub?: ReactNode }) {
  return (
    <div className="px-3 py-2 rounded-lg bg-panel2 border border-line min-w-0">
      <div className="text-[11px] uppercase tracking-wider text-faint">{label}</div>
      <div className="text-xl font-semibold tabular-nums leading-tight mt-0.5">{value}</div>
      {sub && <div className="text-[11px] text-dim mt-0.5 truncate">{sub}</div>}
    </div>
  )
}

export const select = 'h-8 bg-panel2 border border-line rounded-lg px-2 text-[13px] text-ink focus:outline-none focus:border-accent/60'
export const input = 'h-8 bg-panel2 border border-line rounded-lg px-3 text-[13px] text-ink placeholder:text-faint focus:outline-none focus:border-accent/60'
