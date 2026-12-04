// Dashboard. Ports design/mockups/Dashboard.dc.html; LIVE data from GET /api/dashboard?range= (docs/API.md).
import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { LANG_LABEL, mmss } from '../lib/console'
import { costInr, fmtInr, INR_PER_USD, isResolved, savedFromOutcome } from '../lib/money'
import { api } from '../lib/ws'

export type DashboardData = {
  headline: string
  tiles: { resolved_by_ai_pct: number; calls: number; median_latency_ms: number | null; approvals: number; handoffs: number; revenue_saved_inr: number; cost_per_call_usd: number }
  reasons: { reason: string; label: string; count: number }[]
  languages: { lang: string; label: string; count: number }[]
  retention: { requests: number; saved: number; cancelled: number; top_reason: string | null }
  recent: {
    call_id: string; name: string; lang: string; reason: string; handled_by: string; outcome: string; duration_s: number; date: string
    // Per-call money, when the server sends it (otherwise saved comes from the "Saved ₹…" outcome).
    cost_usd?: number | null; cost_inr?: number | null; resolved?: boolean | null; saved_inr?: number | null; upsell_inr?: number | null
  }[]
}
type Range = 'today' | '7d' | '30d'

const RANGES: [Range, string][] = [['today', 'Today'], ['7d', 'Last 7 days'], ['30d', 'Last 30 days']]
const LANG_COLORS = ['#1B2A5C', '#4A63A8', '#B35A12', '#E8A86E', '#C3CADB']
const HANDLED: Record<string, string> = {
  ai: 'AI', ai_approval: 'AI + approval', approval: 'AI + approval', copilot: 'Copilot', copilot_ai: 'Copilot → AI', human: 'Person',
}
const OUTCOME: Record<string, [string, string?]> = {
  resolved: ['Resolved'], handed_off: ['Escalated', '#9A4A0E'], escalated: ['Escalated', '#9A4A0E'], abandoned: ['Caller hung up', '#545B6E'],
  saved: ['Saved', '#1E7A47'], cancelled: ['Cancelled'], order_placed: ['Order placed', '#1E7A47'],
}

const panel: CSSProperties = { flex: '1 1 300px', minWidth: 0, background: '#fff', border: '1px solid var(--line)', borderRadius: 14, padding: 18 }
const ph2: CSSProperties = { margin: '0 0 14px', fontSize: 16 }
const tile: CSSProperties = { background: '#fff', border: '1px solid var(--line)', borderRadius: 14, padding: 16 }
const big: CSSProperties = { fontFamily: 'var(--font-head)', fontSize: 34, fontWeight: 700 }
const th: CSSProperties = { padding: 8, fontWeight: 600 }
const td: CSSProperties = { padding: '10px 8px' }
const inr = (n: number) => '₹' + n.toLocaleString('en-IN')
const pct = (n: number, total: number) => (total ? Math.round((100 * n) / total) : 0)

export default function Dashboard() {
  const [range, setRange] = useState<Range>('today')
  const [data, setData] = useState<DashboardData | null>(null)
  const [err, setErr] = useState<string | null>(null)
  // First load only: if nothing happened today yet, open the last 30 days instead of an empty page.
  const firstLoad = useRef(true)

  useEffect(() => {
    let alive = true
    api<DashboardData>(`/api/dashboard?range=${range}`)
      .then((d) => {
        if (!alive) return
        const wasFirst = firstLoad.current
        firstLoad.current = false
        if (wasFirst && range === 'today' && d.tiles.calls === 0) { setRange('30d'); return }
        setData(d); setErr(null)
      })
      .catch((e: Error) => alive && setErr(e.message))
    return () => { alive = false }
  }, [range])

  const title = RANGES.find(([r]) => r === range)![1]

  return (
    <main style={{ maxWidth: 1280, margin: '0 auto', padding: '28px 24px', display: 'flex', flexDirection: 'column', gap: 22 }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'flex-end', gap: 10 }}>
        <div>
          <h1 style={{ margin: 0, fontFamily: 'var(--font-head)', fontSize: 28 }}>{title}</h1>
          <p style={{ margin: '6px 0 0', fontSize: 15, color: 'var(--muted)' }}>{err ? `Could not load the dashboard: ${err}` : data?.headline ?? 'Loading…'}</p>
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center' }}>
          <label htmlFor="range" style={{ position: 'absolute', width: 1, height: 1, overflow: 'hidden', clip: 'rect(0 0 0 0)' }}>Date range</label>
          <select id="range" value={range} onChange={(e) => setRange(e.target.value as Range)}
            style={{ minHeight: 40, border: '1px solid #C3CADB', borderRadius: 10, padding: '0 10px', background: '#fff', font: "14px 'Inter', sans-serif", color: 'var(--ink)' }}>
            {RANGES.map(([r, l]) => <option key={r} value={r}>{l}</option>)}
          </select>
        </div>
      </div>

      {data && <Body d={data} />}
    </main>
  )
}

function Body({ d }: { d: DashboardData }) {
  const t = d.tiles
  const reasonTotal = d.reasons.reduce((a, r) => a + r.count, 0)
  const langTotal = d.languages.reduce((a, r) => a + r.count, 0)
  const r = d.retention
  const reasonLabel = Object.fromEntries(d.reasons.map((x) => [x.reason, x.label]))
  return (
    <>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(170px, 1fr))', gap: 12 }}>
        <div style={{ background: 'var(--navy)', color: '#fff', borderRadius: 14, padding: 16 }}>
          <div style={{ fontSize: 13, color: 'var(--on-navy)' }}>Resolved by AI</div>
          <div style={{ ...big, color: 'var(--saffron)' }}>{t.resolved_by_ai_pct}%</div>
        </div>
        <Tile label="Calls" value={t.calls.toLocaleString('en-IN')} />
        <Tile label="Median latency" value={t.median_latency_ms == null ? '–' : `${t.median_latency_ms} ms`} />
        <Tile label="Approvals · Handoffs" value={`${t.approvals} · ${t.handoffs}`} />
        <Tile label="Revenue saved" value={inr(t.revenue_saved_inr)} color="var(--green)" />
        <Tile label="Gemini cost per call" value={`$${t.cost_per_call_usd.toFixed(t.cost_per_call_usd < 0.1 ? 3 : 2)}`} />
      </div>

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 16, alignItems: 'stretch' }}>
        <section aria-labelledby="why-h" style={{ ...panel, flex: '1 1 380px' }}>
          <h2 id="why-h" style={ph2}>Why customers called</h2>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10, fontSize: 13 }}>
            {d.reasons.map((x) => {
              const p = pct(x.count, reasonTotal)
              return (
                <div key={x.reason}>
                  <div style={{ display: 'flex', justifyContent: 'space-between' }}><span>{x.label}</span><strong>{p}%</strong></div>
                  <div style={{ height: 10, background: 'var(--tint-navy)', borderRadius: 5, marginTop: 4 }}>
                    <div style={{ width: `${p}%`, height: 10, background: x.reason === 'other' ? '#9AA1B2' : 'var(--navy)', borderRadius: 5 }} />
                  </div>
                </div>
              )
            })}
            {!d.reasons.length && <span style={{ color: 'var(--muted)' }}>No calls in this range.</span>}
          </div>
        </section>

        <section aria-labelledby="lang-h" style={panel}>
          <h2 id="lang-h" style={ph2}>Languages spoken</h2>
          <div role="img" aria-label={d.languages.map((l) => `${l.label} ${pct(l.count, langTotal)}%`).join(', ')} style={{ display: 'flex', height: 28, borderRadius: 8, overflow: 'hidden', background: 'var(--tint-grey)' }}>
            {d.languages.map((l, i) => <div key={l.lang} style={{ width: `${(100 * l.count) / (langTotal || 1)}%`, background: LANG_COLORS[i % LANG_COLORS.length] }} />)}
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 8, marginTop: 14, fontSize: 13 }}>
            {d.languages.map((l, i) => (
              <div key={l.lang}><span style={{ display: 'inline-block', width: 10, height: 10, background: LANG_COLORS[i % LANG_COLORS.length], borderRadius: 2 }} /> {l.label} {pct(l.count, langTotal)}%</div>
            ))}
          </div>
        </section>

        <section aria-labelledby="ret-h" style={panel}>
          <h2 id="ret-h" style={ph2}>Retention</h2>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10, fontSize: 14 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between' }}><span>Cancel requests</span><strong>{r.requests}</strong></div>
            <div style={{ display: 'flex', justifyContent: 'space-between' }}><span>Saved with one offer</span><strong style={{ color: 'var(--green)' }}>{r.saved} ({pct(r.saved, r.requests)}%)</strong></div>
            <div style={{ display: 'flex', justifyContent: 'space-between' }}><span>Cancelled at once on request</span><strong>{r.cancelled}</strong></div>
            <div style={{ fontSize: 13, color: 'var(--muted)', borderTop: '1px solid #EEF0F4', paddingTop: 10 }}>
              {r.top_reason ? `Top reason: ${r.top_reason.toLowerCase()}.` : 'No cancel requests yet.'} Saathi makes one offer at most, then cancels if asked.
            </div>
          </div>
        </section>
      </div>

      <section aria-labelledby="recent-h" style={{ background: '#fff', border: '1px solid var(--line)', borderRadius: 14, padding: 18 }}>
        <h2 id="recent-h" style={{ margin: '0 0 12px', fontSize: 16 }}>Recent calls</h2>
        <div style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', minWidth: 900, borderCollapse: 'collapse', fontSize: 14 }}>
            <thead>
              <tr style={{ textAlign: 'left', color: 'var(--muted)', fontSize: 12, textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                <th style={th}>Customer</th><th style={th}>Language</th><th style={th}>Reason</th><th style={th}>Handled by</th><th style={th}>Outcome</th>
                <th style={th}>Duration</th><th style={th} title={`Gemini cost; USD converted at ₹${INR_PER_USD} per $1`}>Cost</th><th style={th}>Resolved</th><th style={th}>Saved</th>
              </tr>
            </thead>
            <tbody>
              {d.recent.map((c) => {
                const [label, color] = OUTCOME[c.outcome] ?? [c.outcome, /saved|placed|refund/i.test(c.outcome) ? '#1E7A47' : undefined]
                const cost = costInr(c)
                const resolved = c.resolved ?? isResolved(c.outcome)
                const saved = c.saved_inr ?? savedFromOutcome(c.outcome)
                return (
                  <tr key={c.call_id} style={{ borderTop: '1px solid #EEF0F4' }}>
                    <td style={td}>{c.name}</td>
                    <td style={td}>{LANG_LABEL[c.lang] ?? c.lang}</td>
                    <td style={td}>{reasonLabel[c.reason] ?? c.reason}</td>
                    <td style={td}>{HANDLED[c.handled_by] ?? c.handled_by}</td>
                    <td style={{ ...td, color, fontWeight: color ? 600 : undefined }}>{label}</td>
                    <td style={td}>{mmss(c.duration_s ?? 0)}</td>
                    <td style={td}>{cost != null ? fmtInr(cost) : '—'}</td>
                    <td style={{ ...td, color: resolved ? '#1E7A47' : resolved === false ? '#9A4A0E' : undefined }}>{resolved == null ? '—' : resolved ? 'Yes' : 'No'}</td>
                    <td style={td}>
                      {saved ? <span style={{ color: '#1E7A47', fontWeight: 600 }}>{fmtInr(saved)}</span> : '—'}
                      {c.upsell_inr ? <div style={{ fontSize: 12, color: 'var(--muted)' }}>+ {fmtInr(c.upsell_inr)} upsell</div> : null}
                    </td>
                  </tr>
                )
              })}
              {!d.recent.length && <tr><td colSpan={9} style={{ ...td, color: 'var(--muted)' }}>No calls yet.</td></tr>}
            </tbody>
          </table>
        </div>
      </section>
    </>
  )
}

function Tile({ label, value, color }: { label: string; value: string; color?: string }) {
  return (
    <div style={tile}>
      <div style={{ fontSize: 13, color: 'var(--muted)' }}>{label}</div>
      <div style={{ ...big, color }}>{value}</div>
    </div>
  )
}
