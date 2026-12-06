// Live state of every call, fed by /ws/console (docs/API.md section 2). Shared by Console and Copilot.
import { useCallback, useEffect, useReducer, useRef, useState } from 'react'
import { requestCode } from './access'
import { USE_MOCKS } from './mock'
import { getIdentity, subscribeIdentity } from './identity'
import { sendMockConsole, subscribeMockConsole } from '../mocks/console'
import { wsUrl, WS_ACCESS_CODE, type Approval, type AuditEntry, type CallSummary, type ConsoleClientMsg, type ConsoleServerMsg, type MemorySource, type Mood, type Role, type ToolCall, memorySource } from './ws'

export type Turn = {
  kind: 'turn'; seq: number; turn_id: string; role: Role; text: string; text_en?: string; lang?: string
  latency_ms?: number | null; interrupted?: boolean; ts: number
  offset_ms?: number   // 6 Dec: ms since the call started = position in the recording
}
export type Chip = { kind: 'tool'; seq: number } & ToolCall
export type Followup = { kind: 'followup'; seq: number; channel: string; text: string; ts: number }
export type Item = Turn | Chip | Followup

export type CallView = {
  summary: CallSummary & { ended?: boolean; duration_s?: number; cost_usd?: number; outcome?: string }
  items: Record<string, Item>     // keyed by turn_id / tool id / followup seq
  otp?: { masked: string; channel: string; sent_at: number; verified?: boolean }
  memory: string[]
  memorySource?: MemorySource | null
  signals?: { mood: Mood; dispute_risk: 'low' | 'medium' | 'high'; dispute_words: string[] }
  brief?: Extract<ConsoleServerMsg, { type: 'copilot_brief' }>
  /** Whispers to me, the teammate who took over (newest last). Live only; the server never replays them. */
  whispers: AgentWhisper[]
}
export type AgentWhisper = Omit<Extract<ConsoleServerMsg, { type: 'whisper' }>, 'type'>

export type ConsoleState = {
  connected: boolean
  calls: Record<string, CallView>
  order: string[]                 // call ids, newest first
  approvals: Record<string, Approval & { resolved?: 'approved' | 'rejected' }>
  audit: AuditEntry[]
  seq: number
}

const empty: ConsoleState = { connected: false, calls: {}, order: [], approvals: {}, audit: [], seq: 0 }

type Action = ConsoleServerMsg | { type: '_open' } | { type: '_closed' }

function upsertCall(s: ConsoleState, summary: CallView['summary']): ConsoleState {
  const prev = s.calls[summary.call_id]
  const view: CallView = prev ? { ...prev, summary: { ...prev.summary, ...summary } } : { summary, items: {}, memory: [], whispers: [] }
  return {
    ...s, calls: { ...s.calls, [summary.call_id]: view },
    order: prev ? s.order : [summary.call_id, ...s.order],
  }
}

function patchCall(s: ConsoleState, id: string, fn: (c: CallView) => CallView): ConsoleState {
  const c = s.calls[id]
  return c ? { ...s, calls: { ...s.calls, [id]: fn(c) } } : s
}

function reduce(s: ConsoleState, m: Action): ConsoleState {
  switch (m.type) {
    case '_open': return { ...s, connected: true }
    case '_closed': return { ...s, connected: false }
    case 'snapshot': {
      // A fresh snapshot replaces everything; history events are replayed right after it.
      let n: ConsoleState = { ...empty, connected: true }
      const recent = m.recent ?? []
      for (const c of [...recent].reverse()) n = upsertCall(n, c)
      for (const c of [...m.calls].sort((a, b) => a.started_at - b.started_at)) n = upsertCall(n, c)
      return { ...n, approvals: Object.fromEntries(m.approvals.map((a) => [a.approval_id, a])) }
    }
    case 'call_started':
    case 'call_updated':
      return upsertCall(s, m.call)
    case 'call_ended': {
      return patchCall(s, m.call_id, (c) => ({ ...c, summary: { ...c.summary, ended: true, outcome: m.outcome, duration_s: m.duration_s,
        cost_usd: m.cost_usd, median_latency_ms: m.median_latency_ms ?? c.summary.median_latency_ms } }))
    }
    case 'transcript': {
      const seq = s.seq + 1
      return {
        ...patchCall(s, m.call_id, (c) => {
          const prev = c.items[m.turn_id] as Turn | undefined
          const turn: Turn = { ...prev, kind: 'turn', seq: prev?.seq ?? seq, turn_id: m.turn_id, role: m.role, text: m.text,
            text_en: m.text_en ?? prev?.text_en, lang: m.lang ?? prev?.lang, latency_ms: m.latency_ms ?? prev?.latency_ms,
            interrupted: m.interrupted ?? prev?.interrupted, ts: m.ts, offset_ms: prev?.offset_ms ?? m.offset_ms }
          return { ...c, items: { ...c.items, [m.turn_id]: turn } }
        }), seq,
      }
    }
    case 'tool_call': {
      const seq = s.seq + 1
      const { type: _t, ...tc } = m
      return {
        ...patchCall(s, m.call_id, (c) => {
          const prev = c.items[m.id] as Chip | undefined
          return { ...c, items: { ...c.items, [m.id]: { ...prev, ...tc, kind: 'tool', seq: prev?.seq ?? seq } } }
        }), seq,
      }
    }
    case 'followup': {
      const seq = s.seq + 1
      return { ...patchCall(s, m.call_id, (c) => ({ ...c, items: { ...c.items, [`f${seq}`]: { kind: 'followup', seq, channel: m.channel, text: m.text, ts: m.ts } } })), seq }
    }
    case 'approval_requested':
      return { ...s, approvals: { ...s.approvals, [m.approval.approval_id]: m.approval } }
    case 'approval_resolved': {
      const a = s.approvals[m.approval_id]
      return a ? { ...s, approvals: { ...s.approvals, [m.approval_id]: { ...a, status: m.decision, resolved: m.decision } } } : s
    }
    case 'otp_sent':
      return patchCall(s, m.call_id, (c) => ({ ...c, otp: { masked: maskOtp(m.code_masked ?? m.code), channel: m.channel, sent_at: Date.now() } }))
    case 'otp_status':
      return patchCall(s, m.call_id, (c) => ({ ...c, otp: c.otp && { ...c.otp, verified: m.verified } }))
    case 'memory':
      return patchCall(s, m.call_id, (c) => ({ ...c, memory: m.items, memorySource: memorySource(m) }))
    case 'signals':
      return patchCall(s, m.call_id, (c) => ({ ...c, signals: { mood: m.mood, dispute_risk: m.dispute_risk, dispute_words: m.dispute_words } }))
    case 'copilot_brief':
      return patchCall(s, m.call_id, (c) => ({ ...c, brief: m }))
    case 'audit':
      return { ...s, audit: [m.entry, ...s.audit].slice(0, 50) }
    case 'whisper': {
      const { type: _t, ...w } = m
      return patchCall(s, m.call_id, (c) => ({ ...c, whispers: [...c.whispers, w].slice(-20) }))
    }
    default:
      return s
  }
}

export type Ack = { ok: boolean; error?: string }

/** Connects to /ws/console, reconnects after drops, and exposes `send` that resolves with the ack.
 *  Mocks on and the backend unreachable: switches (for this tab) to the scripted demo in mocks/console.ts. */
export function useConsole() {
  const [state, dispatch] = useReducer(reduce, empty)
  const sock = useRef<WebSocket | null>(null)
  const pending = useRef(new Map<string, (a: Ack) => void>())
  const [retry, setRetry] = useState(0)
  const [mock, setMock] = useState(mockActive)
  // Errors for messages sent with fire() (agent_audio is acked only when it fails).
  const [fireError, setFireError] = useState<string | null>(null)

  useEffect(() => {
    if (mock) {
      dispatch({ type: '_open' })
      return subscribeMockConsole((m) => dispatch(m))
    }
    let closed = false
    let opened = false
    const ws = new WebSocket(wsUrl('/ws/console'))
    sock.current = ws
    const fallback = () => { if (USE_MOCKS && !opened && !closed) { mockActive = true; closed = true; ws.close(); setMock(true) } }
    const timer = setTimeout(fallback, 1500)
    ws.onopen = () => {
      opened = true; clearTimeout(timer); dispatch({ type: '_open' })
      // Who this console is: the name is `by` on later messages and the address for whispers to the agent.
      sendHello(ws)
    }
    ws.onmessage = (e) => {
      const m = JSON.parse(e.data) as ConsoleServerMsg
      if (m.type === 'ack') {
        const fn = pending.current.get(m.req)
        if (fn) { fn({ ok: m.ok, error: m.error }); pending.current.delete(m.req) }
        else if (!m.ok && m.req?.startsWith('f')) setFireError(m.error ?? 'Failed')
      } else dispatch(m)
    }
    ws.onclose = (e) => {
      clearTimeout(timer)
      // If the server ever requires the demo access code here: ask once, then reconnect with ?code=.
      if (e.code === WS_ACCESS_CODE && !closed) { closed = true; void requestCode().then((c) => { if (c) setRetry((n) => n + 1) }) }
      if (!opened) fallback()
      dispatch({ type: '_closed' })
      for (const fn of pending.current.values()) fn({ ok: false, error: 'console disconnected' })
      pending.current.clear()
      if (!closed) setTimeout(() => setRetry((n) => n + 1), 1500)
    }
    return () => { closed = true; clearTimeout(timer); ws.close() }
  }, [retry, mock])

  // "You are" changed in the header: tell the server on the open socket (new name = new `by` and whisper address).
  useEffect(() => subscribeIdentity(() => {
    const ws = sock.current
    if (ws?.readyState === WebSocket.OPEN) sendHello(ws)
  }), [])

  const send = useCallback((msg: ConsoleClientMsg): Promise<Ack> => {
    if (mock) return sendMockConsole(msg)
    const ws = sock.current
    if (!ws || ws.readyState !== WebSocket.OPEN) return Promise.resolve({ ok: false, error: 'console disconnected' })
    const req = `r${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`
    return new Promise((resolve) => {
      pending.current.set(req, resolve)
      ws.send(JSON.stringify({ ...msg, req }))
    })
  }, [mock])

  /** Send without waiting for an ack (audio frames). A failure shows up in fireError. */
  const fire = useCallback((msg: ConsoleClientMsg): boolean => {
    const ws = sock.current
    if (mock || !ws || ws.readyState !== WebSocket.OPEN) return false
    ws.send(JSON.stringify({ ...msg, req: `f${Date.now().toString(36)}` }))
    return true
  }, [mock])

  return { state, send, fire, fireError, clearFireError: () => setFireError(null), mock }
}

function sendHello(ws: WebSocket) {
  const { name, role } = getIdentity()
  ws.send(JSON.stringify({ type: 'hello', role, name, req: 'hello' } satisfies ConsoleClientMsg))
}

/** Once a tab has fallen back to the demo script it stays there (until reload), so pages agree. */
let mockActive = false

/** Consecutive tool chips share one wrapping row, as in the mockup. */
export function groupChips(items: Item[]): (Exclude<Item, Chip> | Chip[])[] {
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

export function sortedItems(c: CallView): Item[] {
  return Object.values(c.items).sort((a, b) => a.seq - b.seq)
}

export function useNow(intervalMs = 1000): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), intervalMs)
    return () => clearInterval(t)
  }, [intervalMs])
  return now
}

export function mmss(s: number): string {
  const v = Math.max(0, Math.round(s))
  return `${String(Math.floor(v / 60)).padStart(2, '0')}:${String(v % 60).padStart(2, '0')}`
}

export const LANG_LABEL: Record<string, string> = {
  hinglish: 'Hinglish', hindi: 'Hindi', 'tamil-english': 'Tamil-English', tamil: 'Tamil', telugu: 'Telugu', marathi: 'Marathi', bengali: 'Bengali', english: 'English', other: 'Other',
}

/** Consoles show only the last 2 digits of an OTP ("••••13"). The backend already sends `code_masked`; an older
 *  backend (or the scripted sample) sends the full `code`, which is masked here so it never reaches the screen. */
export function maskOtp(code: string | undefined): string {
  if (!code) return '••••••'
  if (code.includes('•')) return code
  return '••••' + code.slice(-2)
}
