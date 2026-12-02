// Insights agent, as seen from the console. Ports design/mockups/Insights.dc.html.
// POST /api/insights/ask and /api/insights/draft_sop (docs/API.md). The real conversation happens in the
// Gemini Enterprise app; this page mirrors it. Drafts enter the SOP draft flow (SOPs page).
import { Fragment, useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../lib/ws'

export type Source = string | { label?: string; title?: string; kind?: string; url?: string }
export type Answer = { answer_md: string; bullets: string[]; sources: Source[]; draft_topic?: string }
type Conflict = { kind: string; message: string; blocking: boolean }
export type DraftSop = { area: string; version: number; title: string; steps: string[]; status: 'draft'; calls?: number; conflicts?: Conflict[] }
type Turn = { q: string; a?: Answer; err?: string; draft?: DraftSop | 'loading' | { err: string } }

const btn: CSSProperties = { minHeight: 44, padding: '0 18px', borderRadius: 10, font: "600 14px 'Inter', sans-serif" }
const linkBtn: CSSProperties = { display: 'inline-flex', alignItems: 'center', minHeight: 44, padding: '0 18px', borderRadius: 10, fontWeight: 600, fontSize: 14, textDecoration: 'none' }
const SUGGESTIONS = ['Why did handoffs rise this week?', 'How many cancellations did we save?', 'Which languages are callers using?']

export default function Insights() {
  const [turns, setTurns] = useState<Turn[]>([])
  const [q, setQ] = useState('')
  const [busy, setBusy] = useState(false)
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => { end.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }) }, [turns])

  const patch = (i: number, t: Partial<Turn>) => setTurns((ts) => ts.map((x, j) => (j === i ? { ...x, ...t } : x)))

  async function ask(text: string) {
    const question = text.trim()
    if (!question || busy) return
    const i = turns.length
    setTurns((ts) => [...ts, { q: question }]); setQ(''); setBusy(true)
    try {
      patch(i, { a: await api<Answer>('/api/insights/ask', { method: 'POST', body: JSON.stringify({ question }) }) })
    } catch (e) {
      patch(i, { err: (e as Error).message })
    } finally { setBusy(false) }
  }

  async function draft(i: number) {
    const t = turns[i]
    const topic = t.a?.draft_topic ?? t.q
    patch(i, { draft: 'loading' })
    try {
      patch(i, { draft: await api<DraftSop>('/api/insights/draft_sop', { method: 'POST', body: JSON.stringify({ topic }) }) })
    } catch (e) {
      patch(i, { draft: { err: (e as Error).message } })
    }
  }

  return (
    <main style={{ maxWidth: 880, margin: '0 auto', padding: '28px 24px', display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div>
        <h1 style={{ margin: 0, fontFamily: 'var(--font-head)', fontSize: 28 }}>Saathi Insights agent</h1>
        <p style={{ margin: '6px 0 0', fontSize: 14, color: 'var(--muted)' }}>
          Runs in your Gemini Enterprise app · reads the call log and your SOP folder
        </p>
      </div>

      {turns.length === 0 && (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
          {SUGGESTIONS.map((s) => <button key={s} type="button" onClick={() => ask(s)} style={{ ...btn, minHeight: 40, border: '1px solid #C3CADB', background: '#fff', color: 'var(--navy)', borderRadius: 999 }}>{s}</button>)}
        </div>
      )}

      {turns.map((t, i) => (
        <Fragment key={i}>
          <div style={{ alignSelf: 'flex-end', maxWidth: '80%', background: 'var(--navy)', color: '#fff', borderRadius: '16px 16px 4px 16px', padding: '12px 16px', fontSize: 15 }}>{t.q}</div>
          {!t.a && !t.err && <div role="status" style={{ background: '#fff', border: '1px solid var(--line)', borderRadius: 16, padding: 18, fontSize: 14, color: 'var(--muted)' }}>Reading the call log…</div>}
          {t.err && <div role="alert" style={{ background: '#FBEDEC', borderRadius: 16, padding: 18, fontSize: 14, color: 'var(--red-2)' }}>The Insights agent could not answer: {t.err}</div>}
          {t.a && <AnswerCard a={t.a} canDraft={!t.draft} onDraft={() => draft(i)} />}
          {t.draft === 'loading' && <div role="status" style={{ background: '#fff', border: '2px solid var(--saffron-ink)', borderRadius: 16, padding: 18, fontSize: 14, color: 'var(--muted)' }}>Drafting from the calls people resolved…</div>}
          {t.draft && t.draft !== 'loading' && 'err' in t.draft && <div role="alert" style={{ fontSize: 14, color: 'var(--red-2)' }}>Could not draft the SOP: {t.draft.err}</div>}
          {t.draft && t.draft !== 'loading' && !('err' in t.draft) && <DraftCard d={t.draft} />}
        </Fragment>
      ))}
      <div ref={end} />

      <form onSubmit={(e) => { e.preventDefault(); void ask(q) }} style={{ display: 'flex', gap: 10, alignItems: 'center', background: '#fff', border: '1px solid #C3CADB', borderRadius: 14, padding: '8px 8px 8px 16px' }}>
        <label htmlFor="ask" className="sr">Ask the Insights agent</label>
        <input id="ask" type="text" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask about calls, cancellations, languages…"
          style={{ flex: 1, minWidth: 0, minHeight: 40, border: 0, font: "15px 'Inter', sans-serif", outline: 'none' }} />
        <button type="submit" disabled={busy || !q.trim()} style={{ ...btn, border: 0, background: 'var(--navy)', color: '#fff' }}>{busy ? 'Asking…' : 'Ask'}</button>
      </form>
    </main>
  )
}

function AnswerCard({ a, canDraft, onDraft }: { a: Answer; canDraft: boolean; onDraft: () => void }) {
  return (
    <div style={{ background: '#fff', border: '1px solid var(--line)', borderRadius: 16, padding: 18, display: 'flex', flexDirection: 'column', gap: 12 }}>
      <p style={{ margin: 0, fontSize: 15, lineHeight: 1.55 }}>{boldFirst(a.answer_md)}</p>
      {a.bullets.length > 0 && <ul style={{ margin: 0, paddingLeft: 20, fontSize: 14, lineHeight: 1.6, color: '#3A4152' }}>{a.bullets.map((b, i) => <li key={i}>{inline(b)}</li>)}</ul>}
      {a.sources.length > 0 && (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, fontSize: 12 }}>
          {a.sources.map((s, i) => {
            const label = typeof s === 'string' ? s : s.label ?? s.title ?? s.kind ?? 'source'
            const chip = <span style={{ color: 'var(--navy)', background: 'var(--tint-navy)', borderRadius: 8, padding: '5px 10px' }}>Source: {label}</span>
            return typeof s !== 'string' && s.url ? <a key={i} href={s.url} target="_blank" rel="noreferrer" style={{ textDecoration: 'none' }}>{chip}</a> : <Fragment key={i}>{chip}</Fragment>
          })}
        </div>
      )}
      {canDraft && <button type="button" onClick={onDraft} style={{ ...btn, alignSelf: 'flex-start', border: 0, background: 'var(--saffron-ink)', color: '#fff' }}>Draft an SOP for this</button>}
    </div>
  )
}

function DraftCard({ d }: { d: DraftSop }) {
  const href = `/sops?area=${encodeURIComponent(d.area)}`
  return (
    <div style={{ background: '#fff', border: '2px solid var(--saffron-ink)', borderRadius: 16, padding: 18, display: 'flex', flexDirection: 'column', gap: 10 }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', gap: 8, alignItems: 'center' }}>
        <h2 style={{ margin: 0, fontSize: 17 }}>Draft SOP: {d.title} <span style={{ fontWeight: 500, color: 'var(--muted)' }}>· v{d.version}</span></h2>
        <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--saffron-ink-2)', background: 'var(--tint-saffron)', borderRadius: 999, padding: '4px 10px' }}>Draft · not live</span>
      </div>
      <ol style={{ margin: 0, paddingLeft: 20, fontSize: 14, lineHeight: 1.6 }}>{d.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
      <div style={{ fontSize: 13, color: 'var(--muted)' }}>{d.calls ? `Drafted from ${d.calls} call${d.calls === 1 ? '' : 's'} people resolved.` : 'Drafted from calls people resolved.'} Saved as a draft in SOPs; nothing changes until it passes tests and is published.</div>
      {d.conflicts && d.conflicts.length > 0 && (
        <ul style={{ margin: 0, paddingLeft: 20, fontSize: 13, lineHeight: 1.5, color: '#8A5A00' }}>
          {d.conflicts.map((c, i) => <li key={i}>{c.blocking ? 'Blocks publishing: ' : 'Check: '}{c.message}</li>)}
        </ul>
      )}
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
        <Link to={href} style={{ ...linkBtn, background: 'var(--navy)', color: '#fff' }}>Test it in Test Call Lab</Link>
        <Link to={href} style={{ ...linkBtn, border: '1px solid #9AA1B2', color: '#3A4152', background: '#fff' }}>Edit draft</Link>
      </div>
    </div>
  )
}

/** Tiny markdown: **bold** only (the agent bolds its first sentence). */
function inline(md: string): ReactNode[] {
  return md.split(/(\*\*[^*]+\*\*)/g).filter(Boolean).map((p, i) => (p.startsWith('**') ? <strong key={i}>{p.slice(2, -2)}</strong> : p))
}

function boldFirst(md: string): ReactNode[] {
  if (md.includes('**')) return inline(md)
  const m = /^(.+?[.!?])(\s.*)?$/s.exec(md)
  return m ? [<strong key="b">{m[1]}</strong>, m[2] ?? ''] : [md]
}
