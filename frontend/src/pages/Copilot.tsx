// Copilot + hand-back. Ports design/mockups/Copilot.dc.html.
// Live: the call in copilot mode (or ?call=<id> from the console's "Take over") over /ws/console.
// Mocks on and no backend: the scripted demo calls from src/mocks/console.ts (via useConsole).
import { useEffect, useState, type CSSProperties } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { fromBase64, playPcm16 } from '../lib/audio'
import { LANG_LABEL, sortedItems, useConsole, type Ack, type AgentWhisper, type CallView, type Chip, type ConsoleState, type Item } from '../lib/console'
import { LISTEN_LABEL, LISTEN_NOTE, useListen } from '../lib/listen'
import { useIdentity } from '../lib/identity'
import { useTalk } from '../lib/voice'
import type { ConsoleClientMsg } from '../lib/ws'

type Send = (m: ConsoleClientMsg) => Promise<Ack>
type Fire = (m: ConsoleClientMsg) => boolean

const card: CSSProperties = { background: '#fff', border: '1px solid var(--line)', borderRadius: 16, padding: 16 }
const h2: CSSProperties = { margin: '0 0 8px', fontSize: 13, fontWeight: 600, color: 'var(--muted)', letterSpacing: '0.04em', textTransform: 'uppercase' }
const pill = (color: string, bg: string): CSSProperties => ({ fontSize: 12, fontWeight: 600, color, background: bg, borderRadius: 999, padding: '4px 10px' })
const row = (bg: string): CSSProperties => ({ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 16, background: bg, borderRadius: 12, padding: '12px 14px', fontSize: 14 })
const bigBtn: CSSProperties = { minHeight: 52, border: 0, borderRadius: 12, background: 'var(--navy)', color: '#fff', font: "600 16px 'Inter', sans-serif" }
const inr = (n: number) => '₹' + n.toLocaleString('en-IN')
const MOOD = { positive: 'happy', neutral: 'calm', negative: 'upset' } as const

export default function Copilot() {
  const { state, send, fire, fireError, clearFireError, mock } = useConsole()
  const [params] = useSearchParams()
  const id = pickCall(state, params.get('call'))
  if (id) return <CopilotView key={id} call={state.calls[id]} send={send} fire={fire} fireError={fireError} clearFireError={clearFireError} sample={mock} />
  return (
    <main style={{ maxWidth: 880, margin: '0 auto', padding: 24 }}>
      <div style={{ ...card, padding: 32, textAlign: 'center', color: 'var(--muted)' }}>
        <p style={{ margin: 0, fontSize: 15 }}>{state.connected ? 'No call needs you right now.' : 'Connecting to Saathi…'}</p>
        <p style={{ margin: '8px 0 0', fontSize: 13 }}>Calls switch here when Saathi hands over, or when you tap “Take over” on <Link to="/console">Live calls</Link>.</p>
      </div>
    </main>
  )
}

/** ?call= wins; otherwise the newest live call waiting for or led by a person. */
function pickCall(s: ConsoleState, wanted: string | null): string | undefined {
  if (wanted && s.calls[wanted]) return wanted
  const needs = (id: string) => { const c = s.calls[id].summary; return !c.ended && (c.state === 'copilot' || c.copilot?.phase === 'waiting' || c.copilot?.phase === 'active') }
  return s.order.find((id) => needs(id) && s.calls[id].summary.copilot?.phase === 'waiting') ?? s.order.find(needs)
}

function CopilotView({ call, send, fire, fireError, clearFireError, sample }: { call: CallView; send: Send; fire: Fire; fireError: string | null; clearFireError: () => void; sample: boolean }) {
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
  const by = useIdentity().name   // "You are" in the header
  const [busy, setBusy] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [note, setNote] = useState('')
  const [sayText, setSayText] = useState('')
  const [said, setSaid] = useState<string | null>(null)
  const listen = useListen(s.ended ? undefined : s.call_id)
  const talk = useTalk(s.call_id, fire)

  // The prepared action counts as done once we ran it, or the backend reports that tool finished.
  const approved = ranPrepared || (!!seen && !brief?.prepared_action && phase === 'active')
    || (!!prepared && items.some((i) => i.kind === 'tool' && i.tool === prepared.tool && (i.status === 'done' || i.status === 'approved') && i.mode === 'copilot'))
  const leading = phase === 'active' && !handedBack && !s.ended
  // Only the console whose name took over may speak (agent_audio / say); others can still watch.
  const leader = s.copilot?.by ?? null
  const mine = leading && (!leader || leader === by)
  const stopTalk = talk.stop
  useEffect(() => { if (!mine) stopTalk() }, [mine, stopTalk])   // handed back, call ended, or someone else leads: mic off

  // Talk = hear the call (Listen) and send your mic to the caller. Both start inside this click.
  function toggleTalk() {
    clearFireError()
    if (!talk.on && listen.status !== 'on' && listen.status !== 'connecting') listen.toggle()
    talk.toggle()
  }

  async function sayIt(text: string) {
    const t = text.trim()
    if (!t) return
    setSaid(null)
    await act('say', { type: 'say', call_id: s.call_id, text: t }, () => { setSaid(t); setSayText('') })
  }
  const canHandBack = leading && (approved || !prepared)
  const defaultNote = prepared && approved
    ? (prepared.tool === 'cancel_subscription' ? 'Subscription cancelled, confirmed by the supervisor' : `${prepared.label} approved by the supervisor`)
    : 'Supervisor handled the request'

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
      {handedBack && <div role="status" style={{ background: 'var(--green)', color: '#fff', padding: '12px 32px', fontSize: 14, fontWeight: 500 }}>Handed back. Saathi is confirming {approved && prepared ? (prepared.tool === 'refund_order' ? 'the refund' : prepared.tool === 'cancel_subscription' ? 'the cancellation' : 'the decision') : 'next steps'} with {first} in {LANG_LABEL[s.lang] ?? s.lang} and will close the ticket.</div>}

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

          {mine && call.whispers.length > 0 && <Whispers items={call.whispers} />}

          {leading && (
            <div style={{ ...card, border: '2px solid var(--maroon)' }}>
              <h2 style={{ ...h2, color: 'var(--maroon)' }}>Speak to {first}</h2>
              {mine ? (
                <>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 8 }}>
                    <button type="button" onClick={listen.toggle} disabled={sample || listen.status === 'connecting'} aria-pressed={listen.status === 'on'}
                      style={{ minHeight: 48, border: '1px solid #C3CADB', borderRadius: 10, font: "600 14px 'Inter', sans-serif", ...(listen.status === 'on' ? { background: 'var(--navy)', color: '#fff' } : { background: 'var(--tint-navy)', color: 'var(--navy)' }) }}>
                      {LISTEN_LABEL[listen.status]}
                    </button>
                    <button type="button" onClick={toggleTalk} disabled={sample} aria-pressed={talk.on}
                      style={{ minHeight: 48, border: 0, borderRadius: 10, color: '#fff', font: "600 14px 'Inter', sans-serif", background: talk.on ? 'var(--maroon)' : 'var(--green)' }}>
                      {talk.on ? 'Mute my mic' : `Talk to ${first}`}
                    </button>
                  </div>
                  {talk.on && <div aria-hidden style={{ height: 6, borderRadius: 3, background: 'var(--tint-grey)', marginTop: 10, overflow: 'hidden' }}><div style={{ height: '100%', width: `${Math.min(100, talk.level * 600)}%`, background: 'var(--green)' }} /></div>}
                  <div role="status" style={{ fontSize: 12, color: 'var(--muted)', marginTop: 8 }}>
                    {sample ? 'Sample calls have no audio.'
                      : talk.error ?? fireError ?? (talk.on ? `Your voice goes to ${first}. Saathi keeps listening and translating.` : LISTEN_NOTE[listen.status] ?? `Talk sends your mic to ${first}; Listen lets you hear the call.`)}
                  </div>
                  <label htmlFor="say" style={{ display: 'block', fontSize: 12, color: 'var(--muted)', marginTop: 12 }}>Or have Saathi say it in her voice (word for word, one turn)</label>
                  <div style={{ display: 'flex', gap: 6, marginTop: 6 }}>
                    <input id="say" value={sayText} onChange={(e) => setSayText(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') void sayIt(sayText) }}
                      placeholder={`In ${LANG_LABEL[s.lang] ?? s.lang} or English`}
                      style={{ flex: 1, minWidth: 0, minHeight: 44, border: '1px solid #C3CADB', borderRadius: 10, padding: '0 12px', font: "14px 'Inter', sans-serif" }} />
                    <button type="button" disabled={busy != null || !sayText.trim()} onClick={() => void sayIt(sayText)}
                      style={{ minHeight: 44, padding: '0 14px', border: 0, borderRadius: 10, background: 'var(--navy)', color: '#fff', font: "600 14px 'Inter', sans-serif" }}>Say</button>
                  </div>
                  {said && <div role="status" style={{ fontSize: 12, color: 'var(--green)', marginTop: 6 }}>Saathi is saying: “{said}”</div>}
                </>
              ) : (
                <p style={{ margin: 0, fontSize: 14 }}>{leader} took over this call; only they can speak to {first}. You can still whisper to them from <Link to={`/console?call=${s.call_id}`}>Live calls</Link>.</p>
              )}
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
              {mine && (
                <button type="button" disabled={busy != null} onClick={() => void sayIt(brief.suggested_reply)}
                  style={{ marginTop: 12, minHeight: 40, padding: '0 14px', border: '1px solid var(--navy)', borderRadius: 10, background: '#fff', color: 'var(--navy)', font: "600 14px 'Inter', sans-serif" }}>
                  {busy === 'say' ? 'Sending…' : 'Have Saathi say this'}
                </button>
              )}
            </div>
          )}

          {prepared && (
            <div style={{ ...card, border: '2px solid var(--maroon)' }}>
              <h2 style={{ ...h2, color: 'var(--maroon)' }}>Prepared action</h2>
              {prepared.tool === 'cancel_subscription' ? (
                <CancelDetail prepared={prepared} otp={prepared.otp_verified ?? (s.otp_verified || !!call.otp?.verified)} first={first} />
              ) : (
                <>
                  <div style={{ fontSize: 17, fontWeight: 600 }}>{prepared.label}</div>
                  <div style={{ fontSize: 13, color: 'var(--muted)', marginTop: 4 }}>{actionDetail(prepared.args, prepared.otp_verified ?? (s.otp_verified || !!call.otp?.verified))}</div>
                </>
              )}
              {!approved && !leading && !handedBack && <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 10 }}>Take over first to {prepared.tool === 'cancel_subscription' ? 'confirm' : 'approve'} this.</div>}
              {!approved ? (
                <button type="button" disabled={busy != null || !leading} onClick={() => act('run', { type: 'run_prepared', call_id: s.call_id, by }, () => setRanPrepared(true))}
                  style={{ width: '100%', marginTop: 14, minHeight: 44, border: 0, borderRadius: 10, background: 'var(--green)', color: '#fff', font: "600 15px 'Inter', sans-serif" }}>
                  {busy === 'run' ? 'Running…' : prepared.tool === 'cancel_subscription' ? 'Confirm cancellation' : approveLabel(prepared.label)}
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
                onClick={() => { talk.stop(); listen.stop(); void act('back', { type: 'hand_back', call_id: s.call_id, note: note.trim() || defaultNote, by }, () => setHandedBack(true)) }}>
                {busy === 'back' ? 'Handing back…' : 'Hand back to Saathi'}
              </button>
            </>
          )}
          {err && <div role="alert" style={{ fontSize: 13, color: 'var(--red-2)' }}>{err}</div>}
          <div style={{ fontSize: 12, color: 'var(--muted)' }}>After hand-back, Saathi confirms in the caller's language, sends the follow-up message and fills in the wrap-up.</div>
          <Link to={`/console?call=${s.call_id}`} style={{ fontSize: 13 }}>Open in Live calls</Link>
        </aside>
      </main>
    </>
  )
}

/** Whispers to me from a supervisor (only my console gets them). Voice ones play on tap. */
function Whispers({ items }: { items: AgentWhisper[] }) {
  const [playing, setPlaying] = useState<number | null>(null)
  return (
    <div role="log" aria-label="Whispers for you" style={{ ...card, border: '2px solid var(--saffron-ink)', background: 'var(--tint-saffron)' }}>
      <h2 style={{ ...h2, color: 'var(--saffron-ink-2)' }}>Whispers for you</h2>
      <ul style={{ listStyle: 'none', margin: 0, padding: 0, display: 'flex', flexDirection: 'column', gap: 8 }}>
        {[...items].reverse().slice(0, 5).map((w) => (
          <li key={w.ts} style={{ fontSize: 14, lineHeight: 1.45 }}>
            <span style={{ fontSize: 12, color: 'var(--muted)' }}>{w.from}{w.from_role ? ` (${w.from_role})` : ''} · {new Date(w.ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}</span>
            <div>
              {w.text ?? (w.audio ? (
                <button type="button" disabled={playing === w.ts}
                  onClick={() => { setPlaying(w.ts); void playPcm16(fromBase64(w.audio!), w.rate ?? 24000).finally(() => setPlaying(null)) }}
                  style={{ marginTop: 4, minHeight: 36, padding: '0 12px', border: '1px solid var(--saffron-ink)', borderRadius: 8, background: '#fff', color: 'var(--saffron-ink-2)', font: "600 13px 'Inter', sans-serif" }}>
                  {playing === w.ts ? 'Playing…' : `▶ Play voice whisper${w.duration_s ? ` (${Math.round(w.duration_s)} s)` : ''}`}
                </button>
              ) : '')}
            </div>
          </li>
        ))}
      </ul>
      <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 8 }}>Only you see these. The caller and Saathi don't.</div>
    </div>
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
  return tool === 'refund_order' ? 'Refund approved' : tool === 'cancel_subscription' ? 'Subscription cancelled' : 'Done'
}

const CANCEL_REASON: Record<string, string> = {
  too_much_product: 'Too much product', too_expensive: 'Too expensive', not_working: 'Not working for them',
  forgot_charge: 'Forgot about the charge', medical_or_hardship: 'Medical or hardship', other: 'Other',
}

/** Prepared cancel_subscription: the plan (from the label "Cancel <plan> · <reason>"), the reason, OTP state.
 *  6 Dec: offers come from the subscriptions SOP (no offer count in the args); the transcript shows what was offered. */
function CancelDetail({ prepared, otp, first }: { prepared: { label: string; args: Record<string, unknown> }; otp: boolean; first: string }) {
  const reason = String(prepared.args.reason ?? 'other')
  const plan = prepared.label.replace(/^Cancel\s+/i, '').split(' · ')[0]
  const offerNote = reason === 'medical_or_hardship' ? 'No offer made (medical or hardship), following the brand\'s SOP'
    : `Following the brand's SOP; ${first} still wants to cancel (any offers are in the transcript)`
  return (
    <>
      <div style={{ fontSize: 17, fontWeight: 600 }}>Cancel subscription</div>
      {plan && <div style={{ fontSize: 14, marginTop: 2 }}>{plan}</div>}
      <dl style={{ display: 'grid', gridTemplateColumns: 'auto 1fr', gap: '4px 12px', margin: '10px 0 0', fontSize: 13 }}>
        <dt style={{ color: 'var(--muted)' }}>Reason</dt><dd style={{ margin: 0, fontWeight: 600 }}>{CANCEL_REASON[reason] ?? reason}</dd>
        <dt style={{ color: 'var(--muted)' }}>Offer</dt><dd style={{ margin: 0 }}>{offerNote}</dd>
        <dt style={{ color: 'var(--muted)' }}>Identity</dt>
        <dd style={{ margin: 0, color: otp ? 'var(--green)' : 'var(--saffron-ink-2)', fontWeight: 600 }}>{otp ? 'OTP verified' : `OTP not verified: confirm it's ${first} before you confirm`}</dd>
      </dl>
    </>
  )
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
  const waiting = c.status === 'confirm_first'  // read-back, waiting for the caller's yes: neutral
  const red = (c.mode === 'copilot' && c.status !== 'done' && !waiting) || ['handed_off', 'blocked', 'rejected', 'error'].includes(c.status)
  const green = (!red && c.status === 'done' && ((c.value_inr ?? 0) > 0 || c.mode === 'copilot')) || c.status === 'approved'
  const [color, bg] = red ? ['var(--maroon)', 'var(--tint-maroon)'] : green ? ['var(--green)', 'var(--tint-green)'] : waiting ? ['#3A4152', 'var(--tint-grey)'] : ['var(--navy)', 'var(--tint-navy)']
  const parts: string[] = []
  if (c.policy_id) parts.push(c.policy_id)
  if (c.tool !== 'verify_otp' && c.tool !== 'send_otp') parts.push(MODE[c.mode])
  if (waiting) parts.push('waiting for caller to confirm')
  if (c.summary) parts.push(c.summary)
  else parts.push(c.status.replace('_', ' '))
  if (c.value_inr && c.tool !== 'refund_order') parts.push(c.tool === 'add_to_next_box' ? `+${inr(c.value_inr)} upsell` : `${inr(c.value_inr)} saved`)
  return <span title={c.agent_identity} style={{ fontSize: 12, fontFamily: 'ui-monospace, monospace', color, background: bg, borderRadius: 8, padding: '6px 10px' }}>{c.tool} → {parts.join(' · ')}</span>
}
