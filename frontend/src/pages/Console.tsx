// Live call console. Ports design/mockups/Main.dc.html: calls list · transcript · supervisor panel.
import { useEffect, useState, type CSSProperties, type ReactNode } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { groupChips, LANG_LABEL, mmss, sortedItems, useConsole, useNow, type CallView, type Chip, type ConsoleState, type Item } from '../lib/console'
import { LISTEN_LABEL, LISTEN_NOTE, useListen } from '../lib/listen'
import { toBase64 } from '../lib/audio'
import { MIC_RATE, useRecorder, WHISPER_MAX_S } from '../lib/voice'
import { useIdentity } from '../lib/identity'
import { callValue, costInr, fmtInr, INR_PER_USD, isResolved, outcomeLabel } from '../lib/money'
import type { Approval, ConsoleClientMsg, WhisperTarget } from '../lib/ws'
import { playingKey, useRecording } from '../lib/recording'
import RecordingPlayer from '../components/RecordingPlayer'

const card: CSSProperties = { background: '#fff', border: '1px solid var(--line)', borderRadius: 16, padding: 16 }
const h2: CSSProperties = { margin: '0 0 10px', fontSize: 13, fontWeight: 600, color: 'var(--muted)', letterSpacing: '0.04em', textTransform: 'uppercase' }
const pill = (color: string, bg: string): CSSProperties => ({ fontSize: 12, fontWeight: 600, color, background: bg, borderRadius: 999, padding: '3px 10px' })
const ctrlBtn: CSSProperties = { minHeight: 44, border: '1px solid #C3CADB', borderRadius: 10, background: 'var(--tint-navy)', color: 'var(--navy)', font: "600 14px 'Inter', sans-serif" }

const STATE_PILL = {
  autopilot: ['Autopilot', 'var(--green)', 'var(--tint-green)'],
  supervised: ['Supervised', 'var(--navy)', 'var(--tint-navy)'],
  copilot: ['Copilot · needs you', 'var(--maroon)', 'var(--tint-maroon)'],
} as const

const MOOD = { positive: ['Happy', 'var(--green)'], neutral: ['Calm', 'var(--green)'], negative: ['Upset', 'var(--maroon)'] } as const
const RISK = { low: ['Low', 'var(--green)'], medium: ['Medium', 'var(--saffron-ink)'], high: ['High', 'var(--maroon)'] } as const
const CHANNEL = { whatsapp: 'WhatsApp', sms: 'SMS', email: 'Email' } as Record<string, string>

const lang = (l?: string) => (l ? LANG_LABEL[l] ?? l : '')
const inr = (n: number) => '₹' + n.toLocaleString('en-IN')
/** Scripted sample calls (dev, backend down) have no recording or history. */
const mockCall = (id: string) => id.startsWith('mock_')

export default function Console() {
  const { state, send, mock } = useConsole()
  const [params, setParams] = useSearchParams()
  const now = useNow()
  const selectedId = params.get('call') && state.calls[params.get('call')!] ? params.get('call')! : pickDefault(state)
  const call = selectedId ? state.calls[selectedId] : undefined
  // Pin the default pick so the view doesn't jump to another call mid-conversation (e.g. right after Approve).
  useEffect(() => { if (selectedId && params.get('call') !== selectedId) setParams({ call: selectedId }, { replace: true }) }, [selectedId, params, setParams])

  return (
    <main style={{ maxWidth: 1400, margin: '0 auto', padding: 24, display: 'flex', flexWrap: 'wrap', gap: 20, alignItems: 'flex-start' }}>
      <CallsList state={state} mock={mock} selected={selectedId} now={now} onSelect={(id) => setParams({ call: id })} />
      {call ? (
        <>
          <Transcript call={call} />
          <SupervisorPanel key={call.summary.call_id} call={call} state={state} send={send} mock={mock} />
        </>
      ) : (
        <section style={{ ...card, flex: '999 1 560px', minWidth: 0, padding: 32, textAlign: 'center', color: 'var(--muted)' }}>
          <p style={{ margin: 0, fontSize: 15 }}>{state.connected ? 'No calls yet.' : 'Connecting to Saathi…'}</p>
          <p style={{ margin: '8px 0 0', fontSize: 13 }}>Open the <Link to="/call" target="_blank">customer call page</Link> and tap “Call NutriPunch”. The call shows up here live.</p>
        </section>
      )}
    </main>
  )
}

function pickDefault(s: ConsoleState): string | undefined {
  return s.order.find((id) => !s.calls[id].summary.ended && s.calls[id].summary.pending_approvals > 0)
    ?? s.order.find((id) => !s.calls[id].summary.ended) ?? s.order[0]
}

// ---------------------------------------------------------------- left: calls list + mini stats
function CallsList({ state, mock, selected, now, onSelect }: { state: ConsoleState; mock: boolean; selected?: string; now: number; onSelect: (id: string) => void }) {
  const live = state.order.filter((id) => !state.calls[id].summary.ended)
  const ended = state.order.filter((id) => state.calls[id].summary.ended)
  const all = state.order.map((id) => state.calls[id].summary)
  const done = all.filter((c) => c.ended)
  const resolved = done.length ? Math.round((100 * done.filter((c) => c.outcome === 'resolved').length) / done.length) : null
  const lats = all.map((c) => c.median_latency_ms).filter((x): x is number => x != null).sort((a, b) => a - b)
  const median = lats.length ? lats[Math.floor(lats.length / 2)] : null

  return (
    <section aria-label="Live calls" style={{ flex: '1 1 260px', minWidth: 0, display: 'flex', flexDirection: 'column', gap: 12 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <h2 style={{ ...h2, margin: 0, fontSize: 14 }}>Live calls ({live.length})</h2>
        {mock ? <span style={{ fontSize: 12, color: 'var(--muted)' }}>Sample data</span>
          : <span style={{ fontSize: 12, color: state.connected ? 'var(--green)' : 'var(--maroon)' }}>{state.connected ? '● Connected' : '● Reconnecting…'}</span>}
      </div>
      {live.map((id) => <CallCard key={id} c={state.calls[id]} selected={id === selected} now={now} onSelect={onSelect} />)}
      {live.length === 0 && <div style={{ ...card, padding: 14, fontSize: 13, color: 'var(--muted)' }}>No live calls right now.</div>}
      {ended.length > 0 && <h2 style={{ ...h2, margin: '6px 0 0' }}>Just ended</h2>}
      {ended.map((id) => <CallCard key={id} c={state.calls[id]} selected={id === selected} now={now} onSelect={onSelect} />)}
      <div style={{ ...card, borderRadius: 12, padding: 14, display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 10 }}>
        <div><div style={{ fontSize: 12, color: 'var(--muted)' }}>Resolved by AI today</div><div style={{ fontSize: 20, fontWeight: 700, color: 'var(--green)' }}>{resolved == null ? '–' : `${resolved}%`}</div></div>
        <div><div style={{ fontSize: 12, color: 'var(--muted)' }}>Median latency</div><div style={{ fontSize: 20, fontWeight: 700, color: 'var(--navy)' }}>{median == null ? '–' : `${median} ms`}</div></div>
      </div>
    </section>
  )
}

function CallCard({ c, selected, now, onSelect }: { c: CallView; selected: boolean; now: number; onSelect: (id: string) => void }) {
  const s = c.summary
  const [label, color, bg] = STATE_PILL[s.state] ?? STATE_PILL.autopilot
  const secs = s.ended ? s.duration_s ?? 0 : (now - s.started_at) / 1000
  return (
    <button type="button" onClick={() => onSelect(s.call_id)} aria-pressed={selected} style={{
      display: 'block', width: '100%', textAlign: 'left', color: 'var(--ink)', background: '#fff', font: 'inherit',
      border: selected ? '2px solid var(--navy)' : '1px solid var(--line)', borderRadius: 12, padding: selected ? 14 : 15, opacity: s.ended ? 0.8 : 1,
    }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <strong style={{ fontSize: 15 }}>{s.name}</strong><span style={{ fontSize: 12, color: 'var(--muted)' }}>{mmss(secs)}</span>
      </div>
      <div style={{ fontSize: 13, color: 'var(--muted)', marginTop: 4 }}>{lang(s.lang)}{s.reason ? ` · ${s.reason}` : ''}</div>
      <div style={{ display: 'flex', gap: 6, marginTop: 10, flexWrap: 'wrap' }}>
        {s.ended ? (
          <span style={pill('var(--muted)', 'var(--tint-grey)')}>Ended · {outcomeLabel(s.outcome)}{costInr(s) != null ? ` · ${fmtInr(costInr(s)!)}` : ''}</span>
        ) : (
          <>
            <span style={pill(color, bg)}>{label}</span>
            {s.pending_approvals > 0 && <span style={pill('var(--saffron-ink-2)', 'var(--tint-saffron)')}>{s.pending_approvals} approval{s.pending_approvals > 1 ? 's' : ''}</span>}
          </>
        )}
      </div>
    </button>
  )
}

// ---------------------------------------------------------------- centre: transcript
function Transcript({ call }: { call: CallView }) {
  const s = call.summary
  const [label, color, bg] = STATE_PILL[s.state] ?? STATE_PILL.autopilot
  const items = sortedItems(call)
  const firstAgent = items.find((i) => i.kind === 'turn' && i.role === 'agent')
  const verified = s.otp_verified || call.otp?.verified
  const rec = useRecording(s.ended && !mockCall(s.call_id) ? s.call_id : null, mockCall(s.call_id))
  const nowKey = playingKey(items, (i) => (i.kind === 'turn' ? i.offset_ms : null), (i) => (i.kind === 'turn' ? i.turn_id : ''), rec)
  const canSeek = s.ended && rec.state !== 'none'
  return (
    <section aria-label="Call transcript" style={{ ...card, flex: '999 1 560px', minWidth: 0, padding: 20, display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', gap: 10, alignItems: 'flex-start' }}>
        <div>
          <h1 style={{ margin: 0, fontFamily: 'var(--font-head)', fontSize: 22 }}>{s.name}</h1>
          <div style={{ fontSize: 13, color: 'var(--muted)', marginTop: 4 }}>
            {s.phone_masked} · identified by caller ID · {verified ? <span style={{ color: 'var(--green)', fontWeight: 600 }}>OTP verified</span> : call.otp ? 'OTP sent, waiting' : 'OTP not verified'}
          </div>
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
          <span style={{ ...pill('var(--navy)', 'var(--tint-navy)'), padding: '4px 10px' }}>{lang(s.lang)}</span>
          {!s.ended && <span style={{ ...pill(color, bg), padding: '4px 10px' }}>{label.replace(' · needs you', '')}</span>}
          <span style={{ ...pill('var(--muted)', 'var(--tint-grey)'), padding: '4px 10px' }}>Background noise filtered</span>
        </div>
      </div>
      {call.memory.length > 0 && (
        <div style={{ fontSize: 13, color: 'var(--navy)', background: 'var(--tint-navy)', borderRadius: 10, padding: '10px 12px' }}>
          <strong>Memory:</strong> {call.memory.slice(0, 3).join(' · ')}
          {call.memorySource === 'memory_bank' ? <span style={{ color: 'var(--muted)' }}> · from Memory Bank</span>
            : call.memorySource === 'local' ? <span style={{ color: 'var(--muted)' }}> · from local memory (Memory Bank fallback)</span> : null}
        </div>
      )}
      {call.otp && (
        <div style={{ fontSize: 13, color: 'var(--saffron-ink-2)', background: 'var(--tint-saffron)', borderRadius: 10, padding: '10px 12px' }}>
          <strong>OTP sent{call.otp.channel ? ` by ${CHANNEL[call.otp.channel] ?? call.otp.channel}` : ''} ·</strong>{' '}
          <span style={{ fontFamily: 'ui-monospace, monospace', fontWeight: 700, letterSpacing: '0.12em' }}>{call.otp.masked}</span>
          {' '}· {call.otp.verified ? '✓ verified' : call.otp.verified === false ? '✗ wrong code given' : 'waiting for the caller to read it out'}
          <span style={{ color: 'var(--muted)' }}> (only the caller sees the full code)</span>
        </div>
      )}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        {groupChips(items).map((g) => Array.isArray(g)
          ? <div key={g[0].id} style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>{g.map((c) => <ToolChip key={c.id} c={c} />)}</div>
          : <Row key={g.kind === 'turn' ? g.turn_id : `f${g.seq}`} item={g} consent={g === firstAgent}
              playing={g.kind === 'turn' && g.turn_id === nowKey} onSeek={canSeek && g.kind === 'turn' && g.offset_ms != null ? () => rec.seek(g.offset_ms!) : undefined} />)}
        {items.length === 0 && <p style={{ margin: 0, fontSize: 13, color: 'var(--muted)' }}>Waiting for the first words…</p>}
        {s.ended && <CallTotals s={s} items={items} />}
        {s.ended && (
          <>
            <RecordingPlayer rec={rec} fallbackDuration={s.duration_s}
              marks={items.flatMap((i) => (i.kind === 'tool' && i.offset_ms != null ? [{ ms: i.offset_ms, label: i.tool }] : []))} />
            {!mockCall(s.call_id) && <Link to={`/calls?call=${encodeURIComponent(s.call_id)}`} style={{ fontSize: 13, color: 'var(--navy)', alignSelf: 'flex-start' }}>Open in Call history</Link>}
          </>
        )}
      </div>
    </section>
  )
}

/** One transcript line. With onSeek (a recording is open), clicking it plays the recording from there. */
export function Row({ item, consent, playing, onSeek }: { item: Exclude<Item, Chip>; consent: boolean; playing?: boolean; onSeek?: () => void }) {
  if (item.kind === 'followup') {
    return (
      <div style={{ alignSelf: 'center', maxWidth: '90%', fontSize: 13, color: 'var(--green)', background: 'var(--tint-green)', borderRadius: 10, padding: '8px 12px' }}>
        <strong>{CHANNEL[item.channel] ?? item.channel} sent:</strong> {item.text}
      </div>
    )
  }
  if (item.role === 'system' || item.role === 'human') {
    return <div {...seekProps(onSeek, playing)} style={{ alignSelf: 'center', maxWidth: '90%', fontSize: 13, color: 'var(--navy)', background: 'var(--tint-navy)', borderRadius: 10, padding: '8px 12px', ...playRing(playing), cursor: onSeek ? 'pointer' : undefined }}>{item.role === 'human' ? <strong>Teammate: </strong> : null}{item.text}{item.role === 'human' && item.text_en && item.text_en.trim() !== item.text.trim() ? <span style={{ color: 'var(--muted)' }}> “{item.text_en}”</span> : null}</div>
  }
  const agent = item.role === 'agent'
  const showEn = item.text_en && item.lang !== 'english' && item.text_en.trim() !== item.text.trim()
  const meta: ReactNode[] = []
  if (agent) {
    meta.push('Saathi')
    if (consent) meta.push('consent line')
    if (item.latency_ms != null) meta.push(`${item.latency_ms} ms`)
    if (item.interrupted) meta.push('interrupted by caller')
  } else {
    if (showEn) meta.push(`“${item.text_en}”`)
    if (item.lang) meta.push(lang(item.lang))
  }
  return (
    <div {...seekProps(onSeek, playing)} style={{
      alignSelf: agent ? 'flex-end' : 'flex-start', maxWidth: '78%', padding: '10px 14px',
      background: agent ? 'var(--navy)' : 'var(--tint-grey)', color: agent ? '#fff' : 'var(--ink)',
      borderRadius: agent ? '14px 14px 4px 14px' : '14px 14px 14px 4px', ...playRing(playing), cursor: onSeek ? 'pointer' : undefined,
    }}>
      <div style={{ fontSize: 14 }}>{item.text || '…'}{item.interrupted ? '…' : ''}</div>
      {agent && showEn && <div style={{ fontSize: 12, color: 'var(--on-navy)', marginTop: 6 }}>“{item.text_en}”</div>}
      <div style={{ fontSize: 12, marginTop: 6, color: agent ? (item.interrupted ? '#FFD3AE' : 'var(--on-navy)') : 'var(--muted)' }}>{meta.join(' · ')}</div>
    </div>
  )
}

/** Clickable transcript line: plays the recording from that point (keyboard too). */
function seekProps(onSeek?: () => void, playing?: boolean) {
  if (!onSeek) return {}
  return { role: 'button', tabIndex: 0, title: 'Play the recording from here', 'aria-current': playing ? ('true' as const) : undefined,
    onClick: onSeek, onKeyDown: (e: React.KeyboardEvent) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSeek() } } }
}
const playRing = (playing?: boolean): CSSProperties => (playing ? { outline: '3px solid var(--saffron)', outlineOffset: 2 } : {})

const CHIP_TONE: Record<string, [string, string]> = {
  pending_approval: ['var(--saffron-ink-2)', 'var(--tint-saffron)'],
  confirm_first: ['#3A4152', 'var(--tint-grey)'],  // 6 Dec: read-back, waiting for the caller's yes (neutral, not an error)
  blocked: ['var(--maroon)', 'var(--tint-maroon)'], rejected: ['var(--maroon)', 'var(--tint-maroon)'], error: ['var(--maroon)', 'var(--tint-maroon)'],
  handed_off: ['var(--maroon)', 'var(--tint-maroon)'], approved: ['var(--green)', 'var(--tint-green)'],
}
const MODE_LABEL = { auto: 'Auto', approval: 'Approval mode', copilot: 'Copilot', off: 'Off' }
const STATUS_LABEL: Record<string, string> = {
  running: 'running…', confirm_first: 'waiting for caller to confirm', pending_approval: 'waiting', approved: 'approved', rejected: 'rejected', blocked: 'blocked', handed_off: 'handed to a human', error: 'error',
}

export function ToolChip({ c }: { c: Chip }) {
  const [color, bg] = CHIP_TONE[c.status] ?? (c.value_inr && c.status === 'done' ? ['var(--green)', 'var(--tint-green)'] : ['var(--navy)', 'var(--tint-navy)'])
  const money = c.value_inr ? (c.tool === 'refund_order' ? inr(c.value_inr) : c.tool === 'add_to_next_box' ? `+${inr(c.value_inr)} upsell` : `${inr(c.value_inr)} saved`) : null
  const parts = [c.policy_id, c.mode !== 'auto' || c.status !== 'done' ? `${MODE_LABEL[c.mode]}${STATUS_LABEL[c.status] ? ' · ' + STATUS_LABEL[c.status] : ''}` : null, c.summary, money]
  const text = parts.filter(Boolean).join(' · ')
  return (
    <span title={`${c.agent_identity ?? ''} ${JSON.stringify(c.args)}`} style={{ fontSize: 12, fontFamily: 'ui-monospace, monospace', color, background: bg, borderRadius: 8, padding: '6px 10px' }}>
      {c.tool} → {text || 'done'}
    </span>
  )
}

// ---------------------------------------------------------------- right: approval, customer, controls
function SupervisorPanel({ call, state, send, mock }: { call: CallView; state: ConsoleState; send: (m: ConsoleClientMsg) => Promise<{ ok: boolean; error?: string }>; mock: boolean }) {
  const s = call.summary
  const listen = useListen(s.ended ? undefined : s.call_id)
  const approvals = Object.values(state.approvals).filter((a) => a.call_id === s.call_id).sort((a, b) => a.created_at - b.created_at)
  const shown = approvals.filter((a) => a.status === 'pending').concat(approvals.filter((a) => a.resolved).slice(-1))
  const [whisper, setWhisper] = useState('')
  const [note, setNote] = useState<string | null>(null)
  // Whisper is for supervisors ("You are" in the header): to Saathi (the AI) or, once someone else took over,
  // to that teammate (only their console gets it).
  const me = useIdentity()
  const supervisor = me.role === 'supervisor'
  const takenBy = s.copilot?.phase === 'active' && s.copilot.by !== me.name ? s.copilot.by : null
  const [pick, setPick] = useState<WhisperTarget>('saathi')
  const target: WhisperTarget = takenBy ? pick : 'saathi'
  const toWhom = target === 'agent' ? `Only ${takenBy} hears it.` : 'Only Saathi hears it.'
  const rec = useRecorder()
  const navigate = useNavigate()
  const mood = MOOD[call.signals?.mood ?? s.mood] ?? MOOD.neutral
  const risk = RISK[call.signals?.dispute_risk ?? s.dispute_risk] ?? RISK.low

  async function doWhisper() {
    const text = whisper.trim()
    if (!text) { document.getElementById('whisper')?.focus(); return }
    const a = await send({ type: 'whisper', call_id: s.call_id, text, target })
    if (a.ok) setWhisper('')
    setNote(a.ok ? `Whisper sent. ${toWhom}` : a.error ?? 'Could not send')
  }

  // Voice whisper: tap to record (up to 30 s), tap again to send.
  async function voiceWhisper() {
    if (rec.recording) { rec.stop(); return }
    setNote(null)
    const to = target
    const pcm = await rec.start()
    if (!pcm) return
    setNote('Sending voice whisper…')
    const a = await send({ type: 'whisper_audio', call_id: s.call_id, audio: toBase64(pcm), rate: MIC_RATE, target: to })
    setNote(a.ok ? `Voice whisper sent. ${to === 'agent' ? `Only ${takenBy} hears it.` : 'Saathi gets it as text within a few seconds.'}` : a.error ?? 'Could not send')
  }

  // Take over = switch the call to Copilot now, then open the Copilot page for it.
  async function takeOver() {
    if (s.copilot?.phase !== 'active') {
      const a = await send({ type: 'take_over', call_id: s.call_id, by: me.name })
      if (!a.ok) { setNote(a.error ?? 'Could not take over'); return }
    }
    navigate(`/copilot?call=${s.call_id}`)
  }

  return (
    <aside aria-label="Supervisor panel" style={{ flex: '1 1 300px', minWidth: 0, display: 'flex', flexDirection: 'column', gap: 14 }}>
      {shown.map((a) => <ApprovalCard key={a.approval_id} a={a} name={s.name.split(' ')[0]} send={send} />)}

      <div style={card}>
        <h2 style={h2}>Customer</h2>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 10, fontSize: 13 }}>
          <div><div style={{ color: 'var(--muted)' }}>Mood</div><div style={{ fontWeight: 600, color: mood[1] }}>{mood[0]}</div></div>
          <div><div style={{ color: 'var(--muted)' }}>Dispute risk</div><div style={{ fontWeight: 600, color: risk[1] }}>{risk[0]}</div></div>
          <div><div style={{ color: 'var(--muted)' }}>Lifetime value</div><div style={{ fontWeight: 600 }}>{inr(s.customer.ltv_inr)}</div></div>
          <div><div style={{ color: 'var(--muted)' }}>Subscriptions</div><div style={{ fontWeight: 600 }}>{s.customer.subscriptions.length ? `${s.customer.subscriptions.length} active` : 'None'}</div></div>
        </div>
      </div>

      {!s.ended && (
        <div style={card}>
          <h2 style={h2}>{supervisor ? 'Supervisor controls' : 'Call controls'}</h2>
          <div style={{ display: 'grid', gridTemplateColumns: `repeat(${supervisor ? 3 : 2}, minmax(0, 1fr))`, gap: 8 }}>
            <button type="button" onClick={listen.toggle} disabled={mock || listen.status === 'connecting'} aria-pressed={listen.status === 'on'}
              title={mock ? 'Sample calls have no audio' : 'Hear the caller and Saathi live'}
              style={listen.status === 'on' ? { ...ctrlBtn, background: 'var(--navy)', color: '#fff' } : ctrlBtn}>{LISTEN_LABEL[listen.status]}</button>
            {supervisor && <button type="button" style={ctrlBtn} onClick={doWhisper}>Whisper</button>}
            <button type="button" onClick={takeOver} style={{ ...ctrlBtn, border: 0, background: s.copilot?.phase === 'waiting' ? 'var(--maroon)' : 'var(--navy)', color: '#fff' }}>Take over</button>
          </div>
          {supervisor ? <>
          {takenBy && (
            <div role="group" aria-label="Whisper to" style={{ display: 'flex', gap: 6, marginTop: 12 }}>
              {([['saathi', 'To Saathi'], ['agent', `To ${takenBy}`]] as const).map(([v, l]) => (
                <button key={v} type="button" aria-pressed={target === v} onClick={() => setPick(v)}
                  style={{ ...ctrlBtn, minHeight: 36, flex: 1, fontSize: 13, ...(target === v ? { background: 'var(--navy)', color: '#fff', border: '1px solid var(--navy)' } : {}) }}>{l}</button>
              ))}
            </div>
          )}
          <label htmlFor="whisper" style={{ display: 'block', fontSize: 12, color: 'var(--muted)', marginTop: 12 }}>
            {target === 'agent' ? `Whisper to ${takenBy} (only they hear it; never the caller or Saathi)` : 'Whisper to Saathi (only the AI hears it)'}
          </label>
          <div style={{ display: 'flex', gap: 6, marginTop: 6 }}>
            <input id="whisper" type="text" value={whisper} onChange={(e) => setWhisper(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') void doWhisper() }}
              placeholder={target === 'agent' ? 'e.g. you can offer a one-time exception' : 'e.g. offer free express delivery'}
              style={{ flex: 1, minWidth: 0, minHeight: 44, border: '1px solid #C3CADB', borderRadius: 10, padding: '0 12px', font: "14px 'Inter', sans-serif" }} />
            <button type="button" onClick={() => void voiceWhisper()} disabled={mock} aria-pressed={rec.recording}
              title={mock ? 'Sample calls have no audio' : rec.recording ? 'Stop and send' : `Record a voice whisper (up to ${WHISPER_MAX_S} s)`}
              style={{ ...ctrlBtn, minWidth: 88, ...(rec.recording ? { background: 'var(--maroon)', color: '#fff', border: '1px solid var(--maroon)' } : {}) }}>
              {rec.recording ? `Send ${rec.seconds}s` : 'Voice'}
            </button>
          </div>
          </> : (
            <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 10 }}>
              Whisper is for supervisors. Switch “You are” in the header to Supervisor to whisper to Saathi or to whoever took over.
            </div>
          )}
          {(rec.error || note || LISTEN_NOTE[listen.status]) && <div role="status" style={{ fontSize: 12, color: 'var(--muted)', marginTop: 6 }}>{rec.error ?? note ?? LISTEN_NOTE[listen.status]}</div>}
        </div>
      )}

      <AuditFeed state={state} callId={s.call_id} />
    </aside>
  )
}

function ApprovalCard({ a, name, send }: { a: Approval & { resolved?: 'approved' | 'rejected' }; name: string; send: (m: ConsoleClientMsg) => Promise<{ ok: boolean; error?: string }> }) {
  const [busy, setBusy] = useState(false)
  const [rejecting, setRejecting] = useState(false)
  const [reason, setReason] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const orderId = typeof a.args.order_id === 'string' ? a.args.order_id : null
  const checks = a.checks.map((c) => `${c.label.replace(' in this call', '').replace(' verified', '').replace(' allows this', '')} ${c.ok ? '✓' : '✗'}`).join(' · ')

  async function act(type: 'approve' | 'reject') {
    setBusy(true); setErr(null)
    const r = await send(type === 'approve' ? { type, approval_id: a.approval_id } : { type, approval_id: a.approval_id, reason: reason.trim() || undefined })
    setBusy(false)
    if (!r.ok) setErr(r.error ?? 'Failed')
  }

  const btn: CSSProperties = { flex: 1, minHeight: 44, borderRadius: 10, font: "600 15px 'Inter', sans-serif" }
  return (
    <div style={{ ...card, border: '2px solid #D9822B' }}>
      <h2 style={{ ...h2, margin: '0 0 4px', color: 'var(--saffron-ink-2)' }}>Needs your approval</h2>
      <div style={{ fontSize: 17, fontWeight: 600 }}>{a.title}{orderId && !a.title.includes(orderId) ? ` · Order #${orderId}` : ''}</div>
      <dl style={{ margin: '10px 0 0', display: 'grid', gridTemplateColumns: 'minmax(0, 0.8fr) minmax(0, 1.2fr)', gap: '6px 12px', fontSize: 13 }}>
        {a.from && <><dt style={{ color: 'var(--muted)' }}>From</dt><dd style={{ margin: 0 }}>{a.from}</dd></>}
        {a.to && <><dt style={{ color: 'var(--muted)' }}>To</dt><dd style={{ margin: 0, fontWeight: 600 }}>{a.to}</dd></>}
        {a.facts.map((f, i) => <FactRow key={i} f={f} />)}
        <dt style={{ color: 'var(--muted)' }}>Checks</dt><dd style={{ margin: 0 }}>{checks}</dd>
      </dl>
      {a.status === 'pending' && !rejecting && (
        <div style={{ display: 'flex', gap: 10, marginTop: 14 }}>
          <button type="button" disabled={busy} onClick={() => act('approve')} style={{ ...btn, border: 0, background: 'var(--green)', color: '#fff' }}>Approve</button>
          <button type="button" disabled={busy} onClick={() => setRejecting(true)} style={{ ...btn, border: '1px solid #9AA1B2', background: '#fff', color: '#3A4152' }}>Reject</button>
        </div>
      )}
      {a.status === 'pending' && rejecting && (
        <div style={{ marginTop: 14 }}>
          <label htmlFor={`rej-${a.approval_id}`} style={{ fontSize: 12, color: 'var(--muted)' }}>Reason (Saathi explains it to {name})</label>
          <input id={`rej-${a.approval_id}`} autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. order already packed"
            onKeyDown={(e) => { if (e.key === 'Enter') void act('reject') }}
            style={{ width: '100%', marginTop: 6, minHeight: 44, border: '1px solid #C3CADB', borderRadius: 10, padding: '0 12px', font: "14px 'Inter', sans-serif" }} />
          <div style={{ display: 'flex', gap: 10, marginTop: 10 }}>
            <button type="button" disabled={busy} onClick={() => act('reject')} style={{ ...btn, border: 0, background: 'var(--maroon)', color: '#fff' }}>Reject</button>
            <button type="button" disabled={busy} onClick={() => setRejecting(false)} style={{ ...btn, border: '1px solid #9AA1B2', background: '#fff', color: '#3A4152' }}>Back</button>
          </div>
        </div>
      )}
      {a.resolved === 'approved' && <div style={{ marginTop: 14, fontSize: 14, fontWeight: 600, color: 'var(--green)', background: 'var(--tint-green)', borderRadius: 10, padding: 12 }}>Approved. Saathi is confirming with {name}.</div>}
      {a.resolved === 'rejected' && <div style={{ marginTop: 14, fontSize: 14, fontWeight: 600, color: 'var(--maroon)', background: 'var(--tint-maroon)', borderRadius: 10, padding: 12 }}>Rejected. Saathi is explaining it to {name}.</div>}
      {err && <div role="alert" style={{ marginTop: 8, fontSize: 13, color: 'var(--red-2)' }}>{err}</div>}
    </div>
  )
}

/** "Order #4417 · Not packed yet" -> Order status: Not packed yet; other facts as-is. */
function FactRow({ f }: { f: string }) {
  const m = /^Order #\d+ · (.+)$/.exec(f)
  return m
    ? <><dt style={{ color: 'var(--muted)' }}>Order status</dt><dd style={{ margin: 0 }}>{m[1]}</dd></>
    : <><dt style={{ color: 'var(--muted)' }}>Details</dt><dd style={{ margin: 0 }}>{f}</dd></>
}

const DECISION_TONE: Record<string, string> = { allowed: 'var(--green)', queued: 'var(--saffron-ink)', blocked: 'var(--maroon)', handed_off: 'var(--maroon)' }

/** Permission audit log (fallback for Agent Identity + Gateway): every tool decision with the agent identity. */
function AuditFeed({ state, callId }: { state: ConsoleState; callId: string }) {
  const rows = state.audit.filter((e) => e.call_id === callId).slice(0, 6)
  if (!rows.length) return null
  return (
    <div style={card}>
      <h2 style={h2}>Permission log</h2>
      <div style={{ fontSize: 12, color: 'var(--muted)', marginBottom: 8 }}>Checked in code before each action · {rows[0].agent_identity}</div>
      <ul style={{ listStyle: 'none', margin: 0, padding: 0, display: 'flex', flexDirection: 'column', gap: 6 }}>
        {rows.map((e, i) => (
          <li key={i} style={{ fontSize: 12, fontFamily: 'ui-monospace, monospace', display: 'flex', gap: 8, justifyContent: 'space-between' }}>
            <span>{e.tool} <span style={{ color: 'var(--muted)' }}>· {e.mode}</span></span>
            <span style={{ color: DECISION_TONE[e.decision] ?? 'var(--ink)', fontWeight: 600 }} title={e.reason}>{e.decision}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** After a call ends: what it cost, how long it took, whether it was resolved, and the money it kept or made. */
function CallTotals({ s, items }: { s: CallView['summary']; items: Item[] }) {
  const cost = costInr(s)
  const resolved = isResolved(s.outcome)
  const { saved, upsell } = callValue(items.filter((i): i is Chip => i.kind === 'tool'))
  const cell = (label: string, value: string, color?: string, hint?: string) => (
    <div title={hint} style={{ minWidth: 0 }}>
      <div style={{ fontSize: 12, color: 'var(--muted)' }}>{label}</div>
      <div style={{ fontSize: 16, fontWeight: 700, color }}>{value}</div>
    </div>
  )
  return (
    <div role="group" aria-label="Call totals" style={{ borderTop: '1px solid var(--line)', paddingTop: 12, display: 'grid', gridTemplateColumns: 'repeat(4, minmax(0, 1fr))', gap: 10 }}>
      {cell('Gemini cost', cost != null ? fmtInr(cost) : '—', undefined,
        s.cost_usd != null ? `$${s.cost_usd.toFixed(4)} at ₹${INR_PER_USD} per $1` : 'The server sent no cost for this call')}
      {cell('Duration', mmss(s.duration_s ?? 0))}
      {s.outcome === 'no_action'
        ? cell('Resolved', 'No action', undefined, 'Nothing was handled: the caller hung up after the greeting, or the only action was rejected or blocked')
        : cell('Resolved', resolved == null ? '—' : resolved ? 'Yes' : 'No', resolved ? 'var(--green)' : resolved === false ? 'var(--maroon)' : undefined,
          s.outcome === 'handed_off' ? 'Handed to a person' : s.outcome === 'abandoned' ? 'The caller hung up' : undefined)}
      {cell('Revenue saved', fmtInr(saved), saved ? 'var(--green)' : undefined, 'Kept by a retention offer instead of a cancel')}
      {upsell > 0 && <div style={{ gridColumn: '1 / -1', fontSize: 12, color: 'var(--muted)' }}>Bonus: upsell {fmtInr(upsell)} (counted apart from revenue saved)</div>}
    </div>
  )
}
