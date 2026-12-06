// Call history (6 Dec): every finished call, searchable (GET /api/calls?limit&cursor&q), and one call in full
// (GET /api/calls/{id}): transcript with English lines, tool chips, takeover / whisper events, follow-ups, cost,
// duration, and the recording (lib/recording.ts) with click-to-seek and the playing line highlighted.
import { useEffect, useState, type CSSProperties } from 'react'
import { useSearchParams } from 'react-router-dom'
import RecordingPlayer from '../components/RecordingPlayer'
import { LANG_LABEL, mmss, type Chip, type Followup, type Turn } from '../lib/console'
import { costInr, fmtInr, outcomeLabel } from '../lib/money'
import { playingKey, useRecording } from '../lib/recording'
import { api, type Mode, type Role, type ToolCall } from '../lib/ws'
import { Row, ToolChip } from './Console'

type CallListItem = {
  call_id: string; customer_id?: string; name: string; phone_masked?: string; lang?: string
  reason?: string; reason_key?: string; started_at: number; ended_at?: number; duration_s?: number
  outcome?: string; handled_by?: string; handoff?: boolean; trigger?: string | null; approvals?: number
  cost_usd?: number | null; median_latency_ms?: number | null; summary_en?: string
  is_sample?: boolean; synthetic?: boolean; dry_run?: boolean; has_recording?: boolean
}
type DetailTurn = { turn_id: string; role: Role; text: string; text_en?: string; lang?: string; latency_ms?: number | null; interrupted?: boolean; ts?: number; offset_ms?: number }
type DetailTool = { id: string; tool: string; args: Record<string, unknown>; mode: Mode; status: ToolCall['status']; policy_id?: string; summary?: string; value_inr?: number; ts?: number; turn_id?: string; offset_ms?: number; agent_identity?: string }
type DetailEvent = { kind: 'handoff' | 'take_over' | 'say' | 'whisper' | 'hand_back' | string; by?: string; text?: string; ts?: number; offset_ms?: number; trigger?: string; target?: string; to?: string }
type CallDetail = CallListItem & {
  status: 'ended' | 'live'; details_available?: boolean
  transcript: DetailTurn[]; tool_calls: DetailTool[]; events: DetailEvent[]
  followups: { channel: string; text: string; ts: number }[]
  recording?: { available: boolean; duration_s?: number }
  latencies?: number[]; interruptions?: number; end_reason?: string
}

type CallPage = { calls: CallListItem[]; next_cursor: string | null }
/** A backend from before 6 Dec answers GET /api/calls with a bare list (live calls only). */
const page = (r: CallPage | CallListItem[]): CallPage => (Array.isArray(r) ? { calls: r, next_cursor: null } : { calls: r.calls ?? [], next_cursor: r.next_cursor ?? null })

const HANDLED: Record<string, string> = { ai: 'Saathi', ai_approval: 'Saathi + approval', copilot: 'Teammate', copilot_ai: 'Teammate → Saathi', human: 'Teammate' }
const OUTCOME_TONE: Record<string, [string, string]> = {
  resolved: ['var(--green)', 'var(--tint-green)'], handed_off: ['var(--maroon)', 'var(--tint-maroon)'],
  abandoned: ['#545B6E', 'var(--tint-grey)'], no_action: ['#545B6E', 'var(--tint-grey)'],
}
const EVENT: Record<string, string> = { handoff: 'Handed to a teammate', take_over: 'Took over', say: 'Had Saathi say', whisper: 'Whisper', hand_back: 'Handed back to Saathi' }
const lang = (l?: string) => (l ? LANG_LABEL[l] ?? l : '–')
const when = (ms: number) => new Date(ms).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
const pill = (color: string, bg: string): CSSProperties => ({ fontSize: 12, fontWeight: 600, color, background: bg, borderRadius: 999, padding: '2px 8px', whiteSpace: 'nowrap' })
const card: CSSProperties = { background: '#fff', border: '1px solid var(--line)', borderRadius: 16 }

export default function CallHistory() {
  const [params, setParams] = useSearchParams()
  const selected = params.get('call')
  const [q, setQ] = useState(params.get('q') ?? '')
  const [query, setQuery] = useState(q)
  const [calls, setCalls] = useState<CallListItem[] | null>(null)
  const [cursor, setCursor] = useState<string | null>(null)
  const [more, setMore] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  // Search as you type (debounced).
  useEffect(() => { const t = window.setTimeout(() => setQuery(q.trim()), 300); return () => window.clearTimeout(t) }, [q])

  useEffect(() => {
    let alive = true
    const qs = new URLSearchParams({ limit: '25' })
    if (query) qs.set('q', query)
    api<CallPage | CallListItem[]>(`/api/calls?${qs}`)
      .then((r) => { if (alive) { const p = page(r); setCalls(p.calls); setCursor(p.next_cursor); setErr(null) } })
      .catch((e: Error) => { if (alive) setErr(`Could not load calls: ${e.message}`) })
    return () => { alive = false }
  }, [query])

  async function loadMore() {
    if (!cursor) return
    setMore(true)
    try {
      const qs = new URLSearchParams({ limit: '25', cursor })
      if (query) qs.set('q', query)
      const r = page(await api<CallPage | CallListItem[]>(`/api/calls?${qs}`))
      setCalls((c) => [...(c ?? []), ...r.calls]); setCursor(r.next_cursor)
    } catch (e) { setErr(`Could not load more: ${(e as Error).message}`) } finally { setMore(false) }
  }

  const open = (id: string | null) => {
    const next = new URLSearchParams(params)
    if (id) next.set('call', id); else next.delete('call')
    setParams(next)
  }

  return (
    <main style={{ maxWidth: 1320, margin: '0 auto', padding: '28px 24px', display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'flex-end', gap: 12 }}>
        <div>
          <h1 style={{ margin: 0, fontFamily: 'var(--font-head)', fontSize: 28 }}>Call history</h1>
          <p style={{ margin: '6px 0 0', fontSize: 15, color: 'var(--muted)' }}>Every finished call: what was said, what Saathi did, who stepped in, and what it cost.</p>
        </div>
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search: name, reason, language, outcome, call id…" aria-label="Search calls"
          style={{ width: 360, maxWidth: '100%', minHeight: 44, border: '1px solid #9AA1B2', borderRadius: 10, padding: '0 12px', font: "15px 'Inter', sans-serif" }} />
      </div>
      {err && <div role="alert" style={{ fontSize: 14, color: 'var(--red-2)' }}>{err}</div>}

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 18, alignItems: 'flex-start' }}>
        <section aria-label="Calls" style={{ ...card, flex: selected ? '1 1 380px' : '1 1 100%', minWidth: 0, overflow: 'hidden' }}>
          {calls == null && !err && <div style={{ padding: 16, fontSize: 14, color: 'var(--muted)' }}>Loading calls…</div>}
          {calls?.length === 0 && <div style={{ padding: 16, fontSize: 14, color: 'var(--muted)' }}>{query ? `No calls match “${query}”.` : 'No calls yet.'}</div>}
          {calls && calls.length > 0 && (selected ? <CompactList calls={calls} selected={selected} onOpen={open} /> : <Table calls={calls} onOpen={open} />)}
          {cursor && (
            <div style={{ padding: 12, borderTop: '1px solid var(--line)' }}>
              <button type="button" onClick={() => void loadMore()} disabled={more} style={{ minHeight: 40, padding: '0 14px', border: '1px solid var(--navy)', borderRadius: 10, background: '#fff', color: 'var(--navy)', font: "600 14px 'Inter', sans-serif" }}>{more ? 'Loading…' : 'Load more'}</button>
            </div>
          )}
        </section>
        {selected && <Detail key={selected} id={selected} onClose={() => open(null)} />}
      </div>
    </main>
  )
}

function Tags({ c }: { c: CallListItem }) {
  return (
    <>
      {c.is_sample && <span style={pill('var(--saffron-ink-2)', 'var(--tint-saffron)')}>Sample</span>}
      {(c.dry_run || c.synthetic) && !c.is_sample && <span style={pill('#545B6E', 'var(--tint-grey)')}>Test</span>}
      {c.has_recording && <span title="Has a recording" style={pill('var(--navy)', 'var(--tint-navy)')}>● Rec</span>}
    </>
  )
}

function Outcome({ o }: { o?: string }) {
  const [c, bg] = OUTCOME_TONE[o ?? ''] ?? ['var(--navy)', 'var(--tint-navy)']
  const t = outcomeLabel(o)
  return <span style={pill(c, bg)}>{t ? t[0].toUpperCase() + t.slice(1) : '–'}</span>
}

function Table({ calls, onOpen }: { calls: CallListItem[]; onOpen: (id: string) => void }) {
  const th: CSSProperties = { textAlign: 'left', fontSize: 12, fontWeight: 600, color: 'var(--muted)', textTransform: 'uppercase', letterSpacing: '0.04em', padding: '12px 14px', borderBottom: '1px solid var(--line)' }
  const td: CSSProperties = { fontSize: 14, padding: '12px 14px', borderBottom: '1px solid #EEF0F4', verticalAlign: 'top' }
  return (
    <div style={{ overflowX: 'auto' }}>
      <table style={{ width: '100%', borderCollapse: 'collapse' }}>
        <thead><tr>{['Customer', 'Date', 'Language', 'Reason', 'Handled by', 'Outcome', 'Cost'].map((h) => <th key={h} scope="col" style={th}>{h}</th>)}</tr></thead>
        <tbody>
          {calls.map((c) => {
            const cost = costInr(c)
            return (
              <tr key={c.call_id} tabIndex={0} onClick={() => onOpen(c.call_id)} onKeyDown={(e) => { if (e.key === 'Enter') onOpen(c.call_id) }}
                style={{ cursor: 'pointer' }} aria-label={`Open the call with ${c.name}`}>
                <td style={td}><div style={{ fontWeight: 600 }}>{c.name}</div><div style={{ display: 'flex', gap: 6, marginTop: 4, flexWrap: 'wrap' }}><Tags c={c} /></div></td>
                <td style={{ ...td, whiteSpace: 'nowrap' }}>{when(c.started_at)}<div style={{ fontSize: 12, color: 'var(--muted)' }}>{mmss(c.duration_s ?? 0)}</div></td>
                <td style={td}>{lang(c.lang)}</td>
                <td style={td}>{c.reason || '–'}</td>
                <td style={td}>{HANDLED[c.handled_by ?? ''] ?? c.handled_by ?? '–'}</td>
                <td style={td}><Outcome o={c.outcome} /></td>
                <td style={{ ...td, whiteSpace: 'nowrap' }}>{cost != null ? fmtInr(cost) : '–'}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

/** With a call open, the list narrows to two-line rows (same fields). */
function CompactList({ calls, selected, onOpen }: { calls: CallListItem[]; selected: string; onOpen: (id: string) => void }) {
  return (
    <ul style={{ listStyle: 'none', margin: 0, padding: 0, maxHeight: '75vh', overflowY: 'auto' }}>
      {calls.map((c) => {
        const cost = costInr(c)
        const on = c.call_id === selected
        return (
          <li key={c.call_id}>
            <button type="button" onClick={() => onOpen(c.call_id)} aria-current={on ? 'true' : undefined}
              style={{ width: '100%', textAlign: 'left', border: 0, borderBottom: '1px solid #EEF0F4', borderLeft: on ? '4px solid var(--navy)' : '4px solid transparent', background: on ? 'var(--tint-navy)' : '#fff', padding: '10px 14px', cursor: 'pointer', font: "14px 'Inter', sans-serif", color: 'var(--ink)' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                <strong>{c.name}</strong><span style={{ fontSize: 12, color: 'var(--muted)', whiteSpace: 'nowrap' }}>{when(c.started_at)}</span>
              </div>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center', marginTop: 4, fontSize: 12, color: '#3A4152' }}>
                <span>{lang(c.lang)}</span>·<span>{c.reason || '–'}</span>·<span>{HANDLED[c.handled_by ?? ''] ?? c.handled_by ?? '–'}</span>
                <Outcome o={c.outcome} />{cost != null && <span>{fmtInr(cost)}</span>}<Tags c={c} />
              </div>
            </button>
          </li>
        )
      })}
    </ul>
  )
}

type Entry =
  | { k: 'turn'; at: number; item: Turn }
  | { k: 'tools'; at: number; chips: Chip[] }
  | { k: 'event'; at: number; e: DetailEvent; key: string }
  | { k: 'followup'; at: number; item: Followup }

/** Turns, tool chips, events and follow-ups in call order (offset_ms, else time since the start). */
function timeline(d: CallDetail): Entry[] {
  const at = (o?: number, ts?: number) => o ?? (ts != null ? ts - d.started_at : Number.MAX_SAFE_INTEGER)
  const raw: Entry[] = [
    ...d.transcript.map((t, i): Entry => ({ k: 'turn', at: at(t.offset_ms, t.ts), item: { kind: 'turn', seq: i, turn_id: t.turn_id, role: t.role, text: t.text, text_en: t.text_en, lang: t.lang, latency_ms: t.latency_ms, interrupted: t.interrupted, ts: t.ts ?? 0, offset_ms: t.offset_ms } })),
    ...d.tool_calls.map((c, i): Entry => ({ k: 'tools', at: at(c.offset_ms, c.ts), chips: [{ kind: 'tool', seq: i, call_id: d.call_id, id: c.id, turn_id: c.turn_id ?? '', tool: c.tool, args: c.args ?? {}, mode: c.mode, status: c.status, policy_id: c.policy_id, summary: c.summary, value_inr: c.value_inr, agent_identity: c.agent_identity, ts: c.ts ?? 0, offset_ms: c.offset_ms }] })),
    ...d.events.map((e, i): Entry => ({ k: 'event', at: at(e.offset_ms, e.ts), e, key: `e${i}` })),
    ...d.followups.map((f, i): Entry => ({ k: 'followup', at: at(undefined, f.ts), item: { kind: 'followup', seq: i, channel: f.channel, text: f.text, ts: f.ts } })),
  ]
  const order = { turn: 0, event: 1, tools: 2, followup: 3 } as const
  raw.sort((a, b) => a.at - b.at || order[a.k] - order[b.k])
  // Consecutive tool chips share one row.
  const out: Entry[] = []
  for (const e of raw) {
    const last = out[out.length - 1]
    if (e.k === 'tools' && last?.k === 'tools') last.chips.push(...e.chips)
    else out.push(e.k === 'tools' ? { ...e, chips: [...e.chips] } : e)
  }
  return out
}

function Detail({ id, onClose }: { id: string; onClose: () => void }) {
  const [d, setD] = useState<CallDetail | null>(null)
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => {
    let alive = true
    api<CallDetail>(`/api/calls/${encodeURIComponent(id)}`)
      .then((r) => { if (alive) setD({ ...r, transcript: r.transcript ?? [], tool_calls: r.tool_calls ?? [], events: r.events ?? [], followups: r.followups ?? [], started_at: r.started_at ?? 0 }) }).catch((e: Error) => { if (alive) setErr(e.message) })
    return () => { alive = false }
  }, [id])
  const noRec = d ? !(d.recording?.available ?? d.has_recording) : undefined
  const rec = useRecording(d ? id : null, noRec)
  if (err) return <section style={{ ...card, flex: '2 1 560px', padding: 20, fontSize: 14, color: 'var(--red-2)' }} role="alert">Could not load this call: {err}</section>
  if (!d) return <section style={{ ...card, flex: '2 1 560px', padding: 20, fontSize: 14, color: 'var(--muted)' }}>Loading the call…</section>

  const entries = timeline(d)
  const turns = entries.filter((e): e is Extract<Entry, { k: 'turn' }> => e.k === 'turn')
  const now = playingKey(turns, (e) => e.item.offset_ms, (e) => e.item.turn_id, rec)
  const firstAgent = turns.find((e) => e.item.role === 'agent')?.item
  const cost = costInr(d)
  const seekable = rec.state !== 'none'
  const stat = (label: string, value: string) => (
    <div><div style={{ fontSize: 12, color: 'var(--muted)' }}>{label}</div><div style={{ fontSize: 15, fontWeight: 700 }}>{value}</div></div>
  )
  return (
    <section aria-label={`Call with ${d.name}`} style={{ ...card, flex: '2 1 560px', minWidth: 0, padding: 20, display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 10, alignItems: 'flex-start', flexWrap: 'wrap' }}>
        <div>
          <h2 style={{ margin: 0, fontFamily: 'var(--font-head)', fontSize: 22 }}>{d.name}</h2>
          <div style={{ fontSize: 13, color: 'var(--muted)', marginTop: 4 }}>{[d.phone_masked, when(d.started_at), d.call_id].filter(Boolean).join(' · ')}</div>
        </div>
        <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
          <span style={pill('var(--navy)', 'var(--tint-navy)')}>{lang(d.lang)}</span><Outcome o={d.outcome} /><Tags c={d} />
          {d.status === 'live' && <span style={pill('var(--green)', 'var(--tint-green)')}>Live now</span>}
          <button type="button" onClick={onClose} aria-label="Close this call" style={{ minHeight: 32, padding: '0 10px', border: '1px solid #C3CADB', borderRadius: 8, background: '#fff', color: '#3A4152', font: "600 13px 'Inter', sans-serif" }}>Close</button>
        </div>
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(110px, 1fr))', gap: 10, borderTop: '1px solid var(--line)', borderBottom: '1px solid var(--line)', padding: '12px 0' }}>
        {stat('Reason', d.reason || '–')}
        {stat('Handled by', HANDLED[d.handled_by ?? ''] ?? d.handled_by ?? '–')}
        {stat('Duration', mmss(d.duration_s ?? 0))}
        {stat('Gemini cost', cost != null ? fmtInr(cost) : '–')}
        {stat('Median reply', d.median_latency_ms != null ? `${d.median_latency_ms} ms` : '–')}
      </div>
      {d.summary_en && <p style={{ margin: 0, fontSize: 14, color: '#3A4152' }}>{d.summary_en}</p>}

      <RecordingPlayer rec={rec} fallbackDuration={d.recording?.duration_s ?? d.duration_s}
        marks={[...d.tool_calls.flatMap((c) => (c.offset_ms != null ? [{ ms: c.offset_ms, label: c.tool }] : [])), ...d.events.flatMap((e) => (e.offset_ms != null ? [{ ms: e.offset_ms, label: EVENT[e.kind] ?? e.kind }] : []))]} />

      {d.details_available === false ? (
        <p style={{ margin: 0, fontSize: 14, color: 'var(--muted)' }}>{d.is_sample
          ? 'No transcript is stored for this sample call. Sample calls feed the Dashboard only.'
          : 'No transcript was stored for this call. Transcripts and recordings are kept for calls from 6 Dec onwards.'}</p>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          {entries.map((e) => {
            if (e.k === 'turn') {
              const o = e.item.offset_ms
              return <Row key={e.item.turn_id} item={e.item} consent={e.item === firstAgent} playing={e.item.turn_id === now} onSeek={seekable && o != null ? () => rec.seek(o) : undefined} />
            }
            if (e.k === 'tools') return <div key={e.chips[0].id} style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>{e.chips.map((c) => <ToolChip key={c.id} c={c} />)}</div>
            if (e.k === 'followup') return <Row key={`f${e.item.seq}`} item={e.item} consent={false} />
            return <EventRow key={e.key} e={e.e} onSeek={seekable && e.e.offset_ms != null ? () => rec.seek(e.e.offset_ms!) : undefined} />
          })}
          {entries.length === 0 && <p style={{ margin: 0, fontSize: 14, color: 'var(--muted)' }}>Nothing was said on this call.</p>}
        </div>
      )}
      {(d.interruptions != null || d.end_reason) && (
        <div style={{ fontSize: 12, color: 'var(--muted)' }}>
          {[d.interruptions ? `${d.interruptions} interruption${d.interruptions === 1 ? '' : 's'}` : null, d.end_reason ? `Ended: ${d.end_reason.replace(/_/g, ' ')}` : null].filter(Boolean).join(' · ')}
        </div>
      )}
    </section>
  )
}

/** Copilot / supervisor event: takeover, say, whisper, hand back. */
function EventRow({ e, onSeek }: { e: DetailEvent; onSeek?: () => void }) {
  const head = e.kind === 'whisper'
    ? `Whisper${e.by ? ` from ${e.by}` : ''} to ${e.target === 'saathi' ? 'Saathi' : e.to ?? 'the teammate'}`
    : `${e.by ? `${e.by}: ` : ''}${EVENT[e.kind] ?? e.kind}${e.trigger ? ` (${e.trigger.replace(/_/g, ' ')})` : ''}`
  return (
    <div onClick={onSeek} role={onSeek ? 'button' : undefined} tabIndex={onSeek ? 0 : undefined} title={onSeek ? 'Play the recording from here' : undefined}
      onKeyDown={(k) => { if (onSeek && (k.key === 'Enter' || k.key === ' ')) { k.preventDefault(); onSeek() } }}
      style={{ alignSelf: 'center', maxWidth: '90%', fontSize: 13, color: 'var(--maroon)', background: 'var(--tint-maroon)', borderRadius: 10, padding: '8px 12px', cursor: onSeek ? 'pointer' : undefined }}>
      <strong>{head}</strong>{e.text && e.kind !== 'handoff' && e.kind !== 'take_over' && e.kind !== 'hand_back' ? `: “${e.text}”` : e.text ? ` · ${e.text}` : ''}
      {e.kind === 'whisper' && <span style={{ color: 'var(--muted)' }}> (the caller doesn't hear whispers)</span>}
    </div>
  )
}
