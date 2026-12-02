// Typed WebSocket helpers. Message shapes mirror docs/API.md — change that file first.
import { reportReachable, reportUnreachable } from './backend'

export type Mode = 'auto' | 'approval' | 'copilot' | 'off'
export type Role = 'customer' | 'agent' | 'human' | 'system'
export type Mood = 'positive' | 'neutral' | 'negative'

// ---- /ws/call ----
export type CallServerMsg =
  | { type: 'ready' }
  | { type: 'call_started'; call_id: string; brand: string; customer: { first_name: string }; max_seconds: number }
  | { type: 'caption'; turn_id: string; role: Role; text: string; partial: boolean; lang?: string }
  | { type: 'interrupted'; turn_id: string }
  | { type: 'turn_complete'; turn_id: string; latency_ms: number | null }
  | { type: 'language'; lang: string; label: string }
  | { type: 'followup'; channel: string; text: string; ts: number }
  | { type: 'status'; state: 'ai' | 'checking' | 'human' }
  | { type: 'call_ended'; reason: string }
  | { type: 'error'; message: string }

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
  status: 'running' | 'done' | 'pending_approval' | 'approved' | 'rejected' | 'blocked' | 'handed_off' | 'error'
  policy_id?: string; summary?: string; value_inr?: number; agent_identity?: string; ts: number
}
export type ConsoleServerMsg =
  | { type: 'snapshot'; calls: CallSummary[]; recent?: (CallSummary & { ended: true; duration_s?: number; cost_usd?: number; outcome?: string })[]; approvals: Approval[] }
  | { type: 'call_started' | 'call_updated'; call: CallSummary }
  | { type: 'call_ended'; call_id: string; outcome: string; cost_usd?: number; duration_s?: number; median_latency_ms?: number | null }
  | { type: 'transcript'; call_id: string; turn_id: string; role: Role; text: string; text_en?: string; lang?: string; partial: boolean; latency_ms?: number; interrupted?: boolean; ts: number }
  | ({ type: 'tool_call' } & ToolCall)
  | { type: 'approval_requested'; approval: Approval }
  | { type: 'approval_resolved'; approval_id: string; call_id?: string; decision: 'approved' | 'rejected'; by: string }
  | { type: 'otp_sent'; call_id: string; code: string; channel: string; expires_s: number }
  | { type: 'otp_status'; call_id: string; verified: boolean }
  | { type: 'memory'; call_id: string; items: string[]; source?: string }
  | { type: 'signals'; call_id: string; mood: Mood; negative_streak: number; dispute_risk: 'low' | 'medium' | 'high'; dispute_words: string[] }
  | { type: 'copilot_brief'; call_id: string; phase?: 'waiting' | 'active'; summary: string; suggested_reply: string; suggested_reply_en?: string; suggested_policy?: string | null; prepared_action?: { tool: string; args: Record<string, unknown>; label: string } | null; trigger: string }
  | { type: 'followup'; call_id: string; channel: string; text: string; ts: number }
  | { type: 'audit'; entry: AuditEntry }
  | { type: 'ack'; req: string; ok: boolean; error?: string }

export type ConsoleClientMsg =
  | { type: 'approve'; approval_id: string; req?: string }
  | { type: 'reject'; approval_id: string; reason?: string; req?: string }
  | { type: 'whisper'; call_id: string; text: string; req?: string }
  | { type: 'take_over'; call_id: string; by?: string; req?: string }
  | { type: 'run_prepared'; call_id: string; by?: string; req?: string }
  | { type: 'hand_back'; call_id: string; note: string; by?: string; req?: string }
  | { type: 'end_call'; call_id: string; req?: string }

// ---- helpers ----
/** Backend origin, e.g. https://saathi-backend-xxxx.a.run.app (build-time VITE_API_BASE). Empty = same origin:
 *  in dev the Vite proxy forwards /api, /healthz and /ws to the local backend. */
export const API_BASE: string = (import.meta.env.VITE_API_BASE ?? '').trim().replace(/\/+$/, '')

/** ws:// or wss:// URL for a backend path, on the API_BASE host (or this page's host): https → wss, http → ws. */
export function wsUrl(path: string): string {
  const base = API_BASE || window.location.origin
  return base.replace(/^http/, 'ws') + path
}

export function apiUrl(path: string): string {
  return API_BASE + path
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(apiUrl(path), { headers: { 'Content-Type': 'application/json' }, ...init })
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
    throw new Error(body.error ?? (typeof body.detail === 'string' ? body.detail : null) ?? res.statusText)
  }
  return res.json() as Promise<T>
}
