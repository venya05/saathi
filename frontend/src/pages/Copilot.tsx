// Copilot + hand-back. Ports design/mockups/Copilot.dc.html.
// Live: the call in copilot mode (or ?call=<id> from the console's "Take over") over /ws/console.
// Mocks on and no call needs a human: the scripted Priya call from src/mocks/copilot.ts.
import { useState, type CSSProperties } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { LANG_LABEL, sortedItems, useConsole, type Ack, type CallView, type Chip, type ConsoleState, type Item } from '../lib/console'
import { USE_MOCKS } from '../lib/mock'
import { getName } from '../lib/sop'
import type { ConsoleClientMsg } from '../lib/ws'
import { useMockCopilot } from '../mocks/copilot'

type Send = (m: ConsoleClientMsg) => Promise<Ack>

const card: CSSProperties = { background: '#fff', border: '1px solid var(--line)', borderRadius: 16, padding: 16 }
const h2: CSSProperties = { margin: '0 0 8px', fontSize: 13, fontWeight: 600, color: 'var(--muted)', letterSpacing: '0.04em', textTransform: 'uppercase' }
const pill = (color: string, bg: string): CSSProperties => ({ fontSize: 12, fontWeight: 600, color, background: bg, borderRadius: 999, padding: '4px 10px' })
const row = (bg: string): CSSProperties => ({ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 16, background: bg, borderRadius: 12, padding: '12px 14px', fontSize: 14 })
const bigBtn: CSSProperties = { minHeight: 52, border: 0, borderRadius: 12, background: 'var(--navy)', color: '#fff', font: "600 16px 'Inter', sans-serif" }
const inr = (n: number) => '₹' + n.toLocaleString('en-IN')
const MOOD = { positive: 'happy', neutral: 'calm', negative: 'upset' } as const

export default function Copilot() {
  const { state, send } = useConsole()
  const [params] = useSearchParams()
  const id = pickCall(state, params.get('call'))
  if (id) return <CopilotView key={id} call={state.calls[id]} send={send} sample={false} />
  if (USE_MOCKS) return <MockCopilot />
  return (
    <main style={{ maxWidth: 880, margin: '0 auto', padding: 24 }}>
      <div style={{ ...card, padding: 32, textAlign: 'center', color: 'var(--muted)' }}>
        <p style={{ margin: 0, fontSize: 15 }}>{state.connected ? 'No call needs you right now.' : 'Connecting to Saathi…'}</p>
        <p style={{ margin: '8px 0 0', fontSize: 13 }}>Calls switch here when Saathi hands over, or when you tap “Take over” on <Link to="/console">Live calls</Link>.</p>
      </div>
    </main>
  )
}

function MockCopilot() {
  const { call, send } = useMockCopilot()
  return <CopilotView call={call} send={send} sample />
}

/** ?call= wins; otherwise the newest live call waiting for or led by a person. */
function pickCall(s: ConsoleState, wanted: string | null): string | undefined {
  if (wanted && s.calls[wanted]) return wanted
  const needs = (id: string) => { const c = s.calls[id].summary; return !c.ended && (c.state === 'copilot' || c.copilot?.phase === 'waiting' || c.copilot?.phase === 'active') }
  return s.order.find((id) => needs(id) && s.calls[id].summary.copilot?.phase === 'waiting') ?? s.order.find(needs)
}

function CopilotView({ call, send, sample }: { call: CallView; send: Send; sample: boolean }) {
  const s = call.summary
  const first = s.name.split(' ')[0]
  const brief = call.brief
  const items = sortedItems(call)
  const [ranPrepared, setRanPrepared] = useState(false)
  const [handedBackLocal, setHandedBack] = useState(false)
  // The backend nulls prepared_action once it has run; keep the last one so the card can say "approved".
  const [seen, setSeen] = useState(brief?.prepared_action ?? null)
  if (brief?.prepared_action && brief.prepared_action !== seen) setSeen(brief.prepared_action)
  const prepared = brief?.prepared_action ?? seen
  const phase = s.copilot?.phase ?? (s.state === 'copilot' ? 'active' : null)
  const handedBack = handedBackLocal || phase === 'handed_back'
  const by = getName()
  const [busy, setBusy] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [note, setNote] = useState('')

  // The prepared action counts as done once we ran it, or the backend reports that tool finished.
  const approved = ranPrepared || (!!seen && !brief?.prepared_action && phase === 'active')
    || (!!prepared && items.some((i) => i.kind === 'tool' && i.tool === prepared.tool && (i.status === 'done' || i.status === 'approved') && i.mode === 'copilot'))
  const leading = phase === 'active' && !handedBack && !s.ended
  const canHandBack = leading && (approved || !prepared)
  const defaultNote = prepared && approved ? `${prepared.label} approved by the supervisor` : 'Supervisor handled the request'

  async function act(key: string, m: ConsoleClientMsg, after?: () => void) {
    setBusy(key); setErr(null)
    const r = await send(m)
    setBusy(null)
    if (r.ok) after?.()
    else setErr(r.error ?? 'Failed')
  }

  return (
    <>
      {leading && <div style={{ background: 'var(--maroon)', color: '#fff', padding: '12px 32px', fontSize: 14, fontWeight: 500 }}>You are leading this call. Saathi is listening, translating and preparing actions.</div>}
      {handedBack && <div role="status" style={{ background: 'var(--green)', color: '#fff', padding: '12px 32px', fontSize: 14, fontWeight: 500 }}>Handed back. Saathi is confirming {approved && prepared ? (prepared.tool === 'refund_order' ? 'the refund' : 'the decision') : 'next steps'} with {first} in {LANG_LABEL[s.lang] ?? s.lang} and will close the ticket.</div>}

      <main style={{ maxWidth: 1400, margin: '0 auto', padding: 24, display: 'flex', flexWrap: 'wrap', gap: 20, alignItems: 'flex-start' }}>
        <section aria-label="Call transcript" style={{ ...card, flex: '999 1 560px', minWidth: 0, padding: 20, display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', gap: 10, alignItems: 'flex-start' }}>
            <div>
              <h1 style={{ margin: 0, fontFamily: 'var(--font-head)', fontSize: 22 }}>{s.name}</h1>
              <div style={{ fontSize: 13, color: 'var(--muted)', marginTop: 4 }}>
                {[s.phone_masked, s.otp_verified || call.otp?.verified ? 'OTP verified' : 'OTP not verified', ...s.customer.subscriptions.slice(0, 1)].join(' · ')}
              </div>
            </div>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
              {sample && <span style={pill('var(--saffron-ink-2)', 'var(--tint-saffron)')}>Sample call</span>}
              <span style={pill('var(--navy)', 'var(--tint-navy)')}>{LANG_LABEL[s.lang] ?? s.lang}</span>
              {s.ended ? <span style={pill('var(--muted)', 'var(--tint-grey)')}>Ended</span>
                : s.state === 'copilot' ? <span style={pill('var(--maroon)', 'var(--tint-maroon)')}>Copilot</span>
                : <span style={pill('var(--green)', 'var(--tint-green)')}>Saathi leading</span>}
            </div>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: '8px 16px', fontSize: 12, fontWeight: 600, color: 'var(--muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
            <div>What was said</div><div>English</div>
          </div>
          {group(items).map((g) => Array.isArray(g)
            ? <div key={g[0].id} style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>{g.map((c) => <ToolChip key={c.id} c={c} />)}</div>
            : <Row key={g.kind === 'turn' ? g.turn_id : `f${g.seq}`} item={g} first={first} />)}
          {items.length === 0 && <p style={{ margin: 0, fontSize: 13, color: 'var(--muted)' }}>Waiting for the first words…</p>}
        </section>

        <aside aria-label="Copilot panel" style={{ flex: '1 1 340px', minWidth: 0, display: 'flex', flexDirection: 'column', gap: 14 }}>
          {phase !== 'active' && !handedBack && !s.ended && (
            <div style={{ ...card, border: '2px solid var(--maroon)' }}>
              <h2 style={{ ...h2, color: 'var(--maroon)' }}>{phase === 'waiting' ? `${first} is waiting for you` : 'Saathi is leading'}</h2>
              <p style={{ margin: 0, fontSize: 14 }}>{phase === 'waiting'
                ? `Saathi told ${first} a teammate is coming${s.copilot?.reason ? ` (${s.copilot.reason})` : ''}. Take over to speak and act.`
                : `Take over to speak to ${first} yourself. Saathi keeps translating and prepares actions for you.`}</p>
              <button type="button" disabled={busy != null} onClick={() => act('take', { type: 'take_over', call_id: s.call_id, by })} style={{ ...bigBtn, width: '100%', marginTop: 14, background: 'var(--maroon)' }}>Take over</button>
            </div>
          )}

          <div style={card}>
            <h2 style={h2}>Summary for you</h2>
            {brief ? (
              <ul style={{ margin: 0, paddingLeft: 18, fontSize: 14, lineHeight: 1.5 }}>
                {bullets(brief.summary).map((b, i) => <li key={i}>{b}</li>)}
                {!/mood:/i.test(brief.summary) && <li>Mood: {MOOD[call.signals?.mood ?? s.mood]} · Dispute risk: {call.signals?.dispute_risk ?? s.dispute_risk}</li>}
              </ul>
            ) : <p style={{ margin: 0, fontSize: 14, color: 'var(--muted)' }}>Saathi writes a summary as soon as the call comes to you.</p>}
          </div>

          {brief?.suggested_reply && (
            <div style={card}>
              <h2 style={h2}>Suggested reply</h2>
              <p style={{ margin: 0, fontSize: 14, lineHeight: 1.5 }}>“{brief.suggested_reply}”</p>
              {brief.suggested_reply_en && brief.suggested_reply_en !== brief.suggested_reply && <p style={{ margin: '6px 0 0', fontSize: 13, lineHeight: 1.5, color: '#3A4152' }}>English: “{brief.suggested_reply_en}”</p>}
              {brief.suggested_policy && <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 8 }}>Based on {brief.suggested_policy}</div>}
            </div>
          )}

          {prepared && (
            <div style={{ ...card, border: '2px solid var(--maroon)' }}>
              <h2 style={{ ...h2, color: 'var(--maroon)' }}>Prepared action</h2>
              <div style={{ fontSize: 17, fontWeight: 600 }}>{prepared.label}</div>
              <div style={{ fontSize: 13, color: 'var(--muted)', marginTop: 4 }}>{actionDetail(prepared.args, s.otp_verified || !!call.otp?.verified)}</div>
              {!approved && !leading && !handedBack && <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 10 }}>Take over first to approve this.</div>}
              {!approved ? (
                <button type="button" disabled={busy != null || !leading} onClick={() => act('run', { type: 'run_prepared', call_id: s.call_id, by }, () => setRanPrepared(true))}
                  style={{ width: '100%', marginTop: 14, minHeight: 44, border: 0, borderRadius: 10, background: 'var(--green)', color: '#fff', font: "600 15px 'Inter', sans-serif" }}>
                  {busy === 'run' ? 'Running…' : approveLabel(prepared.label)}
                </button>
              ) : (
                <div role="status" style={{ marginTop: 14, fontSize: 14, fontWeight: 600, color: 'var(--green)', background: 'var(--tint-green)', borderRadius: 10, padding: 12 }}>{doneLabel(prepared.tool)}</div>
              )}
            </div>
          )}

          {canHandBack && (
            <>
              <label htmlFor="hb-note" style={{ fontSize: 12, color: 'var(--muted)', marginBottom: -8 }}>Note for Saathi (what you decided)</label>
              <input id="hb-note" value={note} onChange={(e) => setNote(e.target.value)} placeholder={defaultNote}
                style={{ minHeight: 44, border: '1px solid #C3CADB', borderRadius: 10, padding: '0 12px', font: "14px 'Inter', sans-serif" }} />
              <button type="button" disabled={busy != null} style={bigBtn}
                onClick={() => act('back', { type: 'hand_back', call_id: s.call_id, note: note.trim() || defaultNote, by }, () => setHandedBack(true))}>
                {busy === 'back' ? 'Handing back…' : 'Hand back to Saathi'}
              </button>
            </>
          )}
          {err && <div role="alert" style={{ fontSize: 13, color: 'var(--red-2)' }}>{err}</div>}
          <div style={{ fontSize: 12, color: 'var(--muted)' }}>After hand-back, Saathi confirms in the caller's language, sends the follow-up message and fills in the wrap-up.</div>
          {!sample && <Link to={`/console?call=${s.call_id}`} style={{ fontSize: 13 }}>Open in Live calls</Link>}
        </aside>
      </main>
    </>
  )
}

function bullets(text: string): string[] {
  return text.split(/\n+|(?<=\.)\s+(?=[A-Z])/).map((t) => t.trim().replace(/\.$/, '')).filter(Boolean)
}

function actionDetail(args: Record<string, unknown>, otp: boolean): string {
  const parts: string[] = []
  if (typeof args.method === 'string') parts.push(`To ${args.method}`)
  else if (args.amount_inr != null) parts.push('To original payment method')
  if (otp) parts.push('OTP verified')
  return parts.join(' · ') || Object.entries(args).map(([k, v]) => `${k}: ${String(v)}`).join(' · ')
}

function approveLabel(label: string): string {
  const verb = label.split(/[ ·]/)[0]
  return `Approve ${verb.toLowerCase()}`
}

function doneLabel(tool: string): string {
  return tool === 'refund_order' ? 'Refund approved' : 'Done'
}

function group(items: Item[]): (Exclude<Item, Chip> | Chip[])[] {
  const out: (Exclude<Item, Chip> | Chip[])[] = []
  for (const it of items) {
    if (it.kind === 'tool') {
      const last = out[out.length - 1]
      if (Array.isArray(last)) last.push(it)
      else out.push([it])
    } else out.push(it)
  }
  return out
}

function Row({ item, first }: { item: Exclude<Item, Chip>; first: string }) {
  if (item.kind === 'followup') {
    return <div style={{ fontSize: 13, color: 'var(--green)', background: 'var(--tint-green)', borderRadius: 10, padding: '8px 12px' }}><strong>Follow-up sent:</strong> {item.text}</div>
  }
  if (item.role === 'system') {
    return <div style={{ fontSize: 13, color: 'var(--navy)', background: 'var(--tint-navy)', borderRadius: 10, padding: '8px 12px' }}>{item.text}</div>
  }
  const who = item.role === 'agent' ? 'Saathi' : item.role === 'human' ? 'You' : first
  const bg = item.role === 'agent' ? 'var(--tint-navy)' : item.role === 'human' ? 'var(--tint-maroon)' : 'var(--tint-grey)'
  const en = item.text_en ?? (item.lang === 'english' ? item.text : '…')
  return (
    <div style={row(bg)}>
      <div><strong>{who}:</strong> {item.text || '…'}{item.interrupted ? '…' : ''}</div>
      <div style={{ color: '#3A4152' }}>{en}</div>
    </div>
  )
}

const MODE = { auto: 'Auto', approval: 'Approval', copilot: 'Copilot', off: 'Off' }

function ToolChip({ c }: { c: Chip }) {
  const red = (c.mode === 'copilot' && c.status !== 'done') || ['handed_off', 'blocked', 'rejected', 'error'].includes(c.status)
  const green = (!red && c.status === 'done' && ((c.value_inr ?? 0) > 0 || c.mode === 'copilot')) || c.status === 'approved'
  const [color, bg] = red ? ['var(--maroon)', 'var(--tint-maroon)'] : green ? ['var(--green)', 'var(--tint-green)'] : ['var(--navy)', 'var(--tint-navy)']
  const parts: string[] = []
  if (c.policy_id) parts.push(c.policy_id)
  if (c.tool !== 'verify_otp' && c.tool !== 'send_otp') parts.push(MODE[c.mode])
  if (c.summary) parts.push(c.summary)
  else parts.push(c.status.replace('_', ' '))
  if (c.value_inr && c.tool !== 'refund_order') parts.push(`${inr(c.value_inr)} saved`)
  return <span title={c.agent_identity} style={{ fontSize: 12, fontFamily: 'ui-monospace, monospace', color, background: bg, borderRadius: 8, padding: '6px 10px' }}>{c.tool} → {parts.join(' · ')}</span>
}
