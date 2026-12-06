// Typed WebSocket helpers. Message shapes mirror docs/API.md — change that file first.
import { CODE_SOCKETS, getCode, requestCode } from './access'
import { reportReachable, reportUnreachable } from './backend'

export type Mode = 'auto' | 'approval' | 'copilot' | 'off'
export type Role = 'customer' | 'agent' | 'human' | 'system'
export type Mood = 'positive' | 'neutral' | 'negative'

// ---- /ws/call ----
export type CallServerMsg =
  | { type: 'ready' }
  | { type: 'call_started'; call_id: string; brand: string; customer: { first_name: string }; max_seconds: number; sandbox?: boolean; run_id?: string }
  | { type: 'caption'; turn_id: string; role: Role; text: string; partial: boolean; lang?: string }
  | { type: 'interrupted'; turn_id: string }
  | { type: 'turn_complete'; turn_id: string; latency_ms: number | null }
  | { type: 'language'; lang: string; label: string }
  | { type: 'followup'; channel: string; text: string; ts: number }
  | { type: 'status'; state: 'ai' | 'checking' | 'human' }
  | { type: 'call_ended'; reason: string }
  | { type: 'error'; message: string; code?: string }   // code: access_code (then close 4401) | daily_limit (then close 4429)

export type CallClientMsg =
  | { type: 'start' }
  | { type: 'end' }
  | { type: 'request_human' }
  | { type: 'playback_state'; playing: boolean }

// ---- /ws/console ----
export type CallSummary = {
  call_id: string; customer_id: string; name: string; phone_masked: string
  lang: string; reason: string | null
  state: 'autopilot' | 'supervised' | 'copilot'
  pending_approvals: number; otp_verified: boolean
  mood: Mood; dispute_risk: 'low' | 'medium' | 'high'
  started_at: number; median_latency_ms: number | null
  customer: { ltv_inr: number; channel: string; subscriptions: string[] }
  copilot?: null | { phase: 'waiting' | 'active' | 'handed_back'; trigger: string; reason: string; by: string | null; since: number }
}
export type Approval = {
  approval_id: string; call_id: string; tool: string; args: Record<string, unknown>
  title: string; from?: string; to?: string; facts: string[]
  checks: { label: string; ok: boolean }[]
  created_at: number; status: 'pending' | 'approved' | 'rejected'
}
export type AuditEntry = {
  ts: number; call_id: string; tool: string; mode: Mode
  decision: 'allowed' | 'queued' | 'blocked' | 'handed_off'
  reason: string; agent_identity: string; args_hash: string
}
export type ToolCall = {
  call_id: string; id: string; turn_id: string; tool: string; args: Record<string, unknown>
  mode: Mode
  status: 'running' | 'done' | 'confirm_first' | 'pending_approval' | 'approved' | 'rejected' | 'blocked' | 'handed_off' | 'error'
  policy_id?: string; summary?: string; value_inr?: number; agent_identity?: string; ts: number
  offset_ms?: number   // 6 Dec: position in the call recording
}
export type ConsoleServerMsg =
  | { type: 'snapshot'; calls: CallSummary[]; recent?: (CallSummary & { ended: true; duration_s?: number; cost_usd?: number; outcome?: string })[]; approvals: Approval[] }
  | { type: 'call_started' | 'call_updated'; call: CallSummary }
  | { type: 'call_ended'; call_id: string; outcome: string; cost_usd?: number; duration_s?: number; median_latency_ms?: number | null }
  | { type: 'transcript'; call_id: string; turn_id: string; role: Role; text: string; text_en?: string; lang?: string; partial: boolean; latency_ms?: number; interrupted?: boolean; ts: number; offset_ms?: number }
  | ({ type: 'tool_call' } & ToolCall)
  | { type: 'approval_requested'; approval: Approval }
  | { type: 'approval_resolved'; approval_id: string; call_id?: string; decision: 'approved' | 'rejected'; by: string }
  | { type: 'otp_sent'; call_id: string; code_masked?: string; code?: string; channel: string; expires_s: number }  // 6 Dec: consoles get code_masked ("••••13") only
  | { type: 'otp_status'; call_id: string; verified: boolean }
  // source is a display label ("Memory Bank" | "memory (local)" | "customer record"); source_code is the stable code.
  | { type: 'memory'; call_id: string; items: string[]; source?: string; source_code?: MemorySource }
  | { type: 'signals'; call_id: string; mood: Mood; negative_streak: number; dispute_risk: 'low' | 'medium' | 'high'; dispute_words: string[] }
  | { type: 'copilot_brief'; call_id: string; phase?: 'waiting' | 'active'; summary: string; suggested_reply: string; suggested_reply_en?: string; suggested_policy?: string | null; prepared_action?: { tool: string; args: Record<string, unknown>; label: string; otp_verified?: boolean } | null; trigger: string }
  | { type: 'followup'; call_id: string; channel: string; text: string; ts: number }
  | { type: 'audit'; entry: AuditEntry }
  | { type: 'ack'; req: string; ok: boolean; error?: string }
  // Whisper for the teammate who took over (only their console gets it; never replayed). Text or voice.
  | { type: 'whisper'; call_id: string; from: string; from_role?: string; target: 'agent'; ts: number; text?: string; audio?: string; rate?: number; duration_s?: number }

export type MemorySource = 'memory_bank' | 'local' | 'customer_record'

/** Where the caller's memory came from: the stable code if the server sends it, else the label (any case). */
export function memorySource(m: { source?: string; source_code?: string }): MemorySource | null {
  const v = (m.source_code || m.source || '').trim().toLowerCase().replace(/[\s-]+/g, '_')
  if (v === 'memory_bank') return 'memory_bank'
  if (v === 'local' || v === 'memory_(local)' || v.includes('local')) return 'local'
  if (v === 'customer_record') return 'customer_record'
  return null
}

export type WhisperTarget = 'saathi' | 'agent'

export type ConsoleClientMsg =
  | { type: 'approve'; approval_id: string; req?: string }
  | { type: 'reject'; approval_id: string; reason?: string; req?: string }
  | { type: 'hello'; role: 'agent' | 'supervisor' | 'manager'; name: string; req?: string }
  | { type: 'whisper'; call_id: string; text: string; target?: WhisperTarget; req?: string }
  | { type: 'whisper_audio'; call_id: string; audio: string; rate: number; target?: WhisperTarget; req?: string }
  | { type: 'agent_audio'; call_id: string; audio: string; rate: number; req?: string }   // acked only on error
  | { type: 'say'; call_id: string; text: string; req?: string }
  | { type: 'take_over'; call_id: string; by?: string; req?: string }
  | { type: 'run_prepared'; call_id: string; by?: string; req?: string }
  | { type: 'hand_back'; call_id: string; note: string; by?: string; req?: string }
  | { type: 'end_call'; call_id: string; req?: string }

// ---- helpers ----
/** Backend origin, e.g. https://saathi-backend-xxxx.a.run.app (build-time VITE_API_BASE). Empty = same origin:
 *  in dev the Vite proxy forwards /api, /healthz and /ws to the local backend. */
export const API_BASE: string = (import.meta.env.VITE_API_BASE ?? '').trim().replace(/\/+$/, '')

/** ws:// or wss:// URL for a backend path, on the API_BASE host (or this page's host): https → wss, http → ws.
 *  /ws/call and /ws/sop carry the demo access code as ?code= (browsers can't set WebSocket headers). */
export function wsUrl(path: string): string {
  const base = API_BASE || window.location.origin
  const code = getCode()
  if (code && CODE_SOCKETS.some((p) => path === p || path.startsWith(p + '?') || path.startsWith(p + '/'))) path += (path.includes('?') ? '&' : '?') + 'code=' + encodeURIComponent(code)
  return base.replace(/^http/, 'ws') + path
}

/** WebSocket close codes from the backend: 4401 = access code missing/wrong, 4429 = daily voice cap reached. */
export const WS_ACCESS_CODE = 4401
export const WS_DAILY_LIMIT = 4429

/** Error from api(): message is the server's text; code is the server's `code` (e.g. access_code, daily_limit). */
export class ApiError extends Error {
  readonly status: number
  readonly code?: string
  /** The whole JSON error body (e.g. 409 tests_required carries `tests` and `can_override`). */
  readonly body?: Record<string, unknown>
  constructor(message: string, status: number, code?: string, body?: Record<string, unknown>) { super(message); this.status = status; this.code = code; this.body = body }
}

export function apiUrl(path: string): string {
  return API_BASE + path
}

export async function api<T>(path: string, init?: RequestInit, tries = 0): Promise<T> {
  const headers = new Headers(init?.headers)
  if (!headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
  const code = getCode()
  if (code) headers.set('X-Demo-Code', code)  // only the deployed backend checks it; harmless elsewhere
  let res: Response
  try {
    res = await fetch(apiUrl(path), { ...init, headers })
  } catch {
    // Network error, DNS, CORS refusal, or the server is down: the banner takes it from here.
    reportUnreachable()
    throw new Error('Backend offline: could not reach the server')
  }
  if (res.status >= 502 && res.status <= 504) reportUnreachable()  // dev proxy / load balancer with no backend
  else reportReachable()
  if (!res.ok) {
    // Our errors are { error }; FastAPI's HTTPException is { detail }.
    const body = await res.json().catch(() => ({}))
    const message: string = body.error ?? (typeof body.detail === 'string' ? body.detail : null) ?? res.statusText
    // Missing or wrong demo access code: ask once, then retry this request with the new code.
    // A wrong code is cleared and asked for again (up to 3 tries); Cancel gives up with the server's message.
    if (res.status === 401 && body.code === 'access_code' && tries < 3) {
      if (await requestCode(tries ? 'That code did not work. ' + message : message)) return api<T>(path, init, tries + 1)
    }
    throw new ApiError(message, res.status, body.code, body)
  }
  return res.json() as Promise<T>
}
