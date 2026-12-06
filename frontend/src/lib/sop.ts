// SOP Manager (FR8) client: shapes, REST and the /ws/sop chat socket. Mirrors docs/API.md sections 3b and 4.
// LIVE data (no mocks): every call goes to the backend.
import { api, wsUrl } from './ws'
import { getName } from './identity'

export type SopInput = {
  area?: string; title: string; group: string
  when_to_use: string; steps: string[]; allowed_tools: string[]
  handoff_rules: string[]; policies: string[]
}
export type SopVersion = SopInput & {
  area: string; version: number; status: 'live' | 'draft' | 'retired'
  created_by: string; source: 'editor' | 'sop_manager' | 'insights' | 'seed'
  request_text?: string; drafted_from?: { agent: 'insights'; calls: number }
  created_at: number; published_at?: number
  last_test?: { run_id: string; passed: boolean; passed_count: number; total: number; at: number }
  // 6 Dec, publish anyway: set when the version went live (tests_total null = published without tests).
  published_with_override?: boolean; tests_passed?: number | null; tests_total?: number | null; tests_label?: string; override_note?: string; published_by?: string
}
export type SopVersionMeta = Pick<SopVersion, 'version' | 'status' | 'created_by' | 'created_at' | 'published_at' | 'request_text'>
  & Partial<Pick<SopVersion, 'last_test' | 'published_with_override' | 'tests_passed' | 'tests_total' | 'tests_label' | 'override_note' | 'published_by'>>
/** 409 tests_required body: the latest results on the version, so the UI can warn before publishing anyway. */
export type TestsState = { tested: boolean; passed: boolean; tests_passed: number | null; tests_total: number | null; run_id: string | null; stale?: boolean }

/** "Published with 2/3 tests passing" / "Published without tests"; null for a normal publish (or no data). */
export function overrideLabel(v: Pick<SopVersion, 'published_with_override' | 'tests_passed' | 'tests_total'> & { override?: boolean }): string | null {
  if (!(v.published_with_override ?? v.override)) return null
  return v.tests_total == null ? 'Published without tests' : `Published with ${v.tests_passed ?? 0}/${v.tests_total} tests passing`
}
export type SopRow = { area: string; title: string; group: string; live_version: number | null; draft_version: number | null; status: 'live' | 'draft'; updated_at: number }
export type SopDetail = { live: SopVersion | null; draft: SopVersion | null; history: SopVersionMeta[] }
export type SopDiff = {
  area: string; from_version: number | null; to_version: number
  steps: { op: 'same' | 'added' | 'removed' | 'changed'; text: string; old_text?: string }[]
  fields: { field: 'title' | 'when_to_use' | 'allowed_tools' | 'handoff_rules' | 'policies'; before: unknown; after: unknown }[]
}
export type Conflict = { kind: 'settings' | 'policy' | 'tool_missing'; message: string; action_key?: string; policy_id?: string; blocking: boolean }
export type Policy = { id: string; title: string; text: string; updated_at?: number }
export type GlossaryEntry = { term: string; kind: string; note?: string; slug?: string }
export type PersonaResult = { persona_id: string; name: string; pass: boolean; note?: string }

export type SopServerMsg =
  | { type: 'transcript'; req?: string; text: string; lang?: string }
  | { type: 'reply'; text: string; kind: 'clarify' | 'info' | 'done'; options?: string[] }
  | { type: 'draft'; area: string; diff: SopDiff; conflicts: Conflict[] }
  | { type: 'test_run'; run_id: string; area: string; version: number; status: 'running' | 'passed' | 'failed'; results: PersonaResult[] }
  | { type: 'published'; area: string; version: number; published_at: number; note?: string; override?: boolean; tests_label?: string; override_note?: string; tests_passed?: number | null; tests_total?: number | null }
  | { type: 'rolled_back'; area: string; live_version: number; discarded_version: number }
  | { type: 'draft_discarded' | 'removed'; area: string; discarded_version: number }
  | { type: 'versions'; area: string; history: SopVersionMeta[] }
  | { type: 'error'; req?: string; code: string; message: string; tests?: TestsState; can_override?: boolean }
export type SopClientMsg =
  | { type: 'say'; text: string }
  | { type: 'audio_end' }
  | { type: 'run_tests'; area: string; version: number }
  | { type: 'publish'; area: string; version: number; override?: boolean; note?: string }
  | { type: 'undo'; area: string }

// ---- who is acting (prototype: no auth, role travels in a header) ----
export type SopRole = 'agent' | 'manager'
export const getRole = (): SopRole => (localStorage.getItem('saathi.role') === 'manager' ? 'manager' : 'agent')
export const setRole = (r: SopRole) => localStorage.setItem('saathi.role', r)
export { getName }   // the console's "You are" name (header, lib/identity.ts)

const j = (method: string, body?: unknown): RequestInit => ({
  method, body: body === undefined ? undefined : JSON.stringify(body),
  // X-Saathi-Name may only carry Latin-1 (fetch rejects other header bytes), so encode anything else.
  headers: { 'Content-Type': 'application/json', 'X-Saathi-Role': getRole(), 'X-Saathi-Name': /^[\x20-\x7e]*$/.test(getName()) ? getName() : encodeURIComponent(getName()) },
})
const enc = encodeURIComponent

// ---- REST ----
export const listSops = () => api<SopRow[]>('/api/sops')
export const getSop = (area: string) => api<SopDetail>(`/api/sops/${enc(area)}`)
export const createSop = (s: SopInput) => api<SopVersion>('/api/sops', j('POST', s))
export const saveDraft = (area: string, s: SopInput) =>
  api<{ draft: SopVersion; diff: SopDiff; conflicts: Conflict[] }>(`/api/sops/${enc(area)}/draft`, j('PUT', s))
export const testVersion = (area: string, v: number) => api<{ run_id: string }>(`/api/sops/${enc(area)}/versions/${v}/test`, j('POST', {}))
/** Publish. With `override`, publishes without passing tests; the backend requires a note (400 note_required). */
export const publishVersion = (area: string, v: number, o?: { override: true; note: string }) =>
  api<SopVersion>(`/api/sops/${enc(area)}/versions/${v}/publish`, j('POST', o ?? {}))
export const rollback = (area: string) => api<{ live: SopVersion }>(`/api/sops/${enc(area)}/rollback`, j('POST', {}))
export const listPolicies = () => api<Policy[]>('/api/policies')
export const updatePolicy = (id: string, p: Partial<Policy>) => api<Policy>(`/api/policies/${enc(id)}`, j('PUT', p))
export const listGlossary = () => api<GlossaryEntry[]>('/api/glossary')
export const addGlossary = (g: GlossaryEntry) => api<GlossaryEntry>('/api/glossary', j('POST', g))
export const deleteGlossary = (slug: string) => api<{ deleted: string }>(`/api/glossary/${enc(slug)}`, j('DELETE'))
export const slugify = (g: GlossaryEntry) => g.slug ?? g.term.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')

// ---- chat socket ----
export type SopSocket = { send: (m: SopClientMsg) => void; sendAudio: (pcm: ArrayBuffer) => void; close: () => void }
export type SopSocketHandlers = {
  onMessage: (m: SopServerMsg) => void; onState: (s: 'connecting' | 'open' | 'closed') => void
  /** The socket closed (any code; 4401 = the demo access code is missing or wrong). */
  onClose?: (e: { code: number; reason: string }) => void
}

/** Opens /ws/sop. Reconnects are left to the caller (re-mount). */
export function connectSop(area: string | null, h: SopSocketHandlers): SopSocket {
  const q = new URLSearchParams({ by: getName(), role: getRole() })
  if (area) q.set('area', area)
  h.onState('connecting')
  const ws = new WebSocket(wsUrl(`/ws/sop?${q}`))
  ws.binaryType = 'arraybuffer'
  let n = 0
  ws.onopen = () => h.onState('open')
  ws.onclose = (e) => { h.onState('closed'); h.onClose?.({ code: e.code, reason: e.reason }) }
  ws.onmessage = (e) => { if (typeof e.data === 'string') h.onMessage(JSON.parse(e.data) as SopServerMsg) }
  return {
    send: (m) => { if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ ...m, req: `r${++n}` })) },
    sendAudio: (pcm) => { if (ws.readyState === WebSocket.OPEN) ws.send(pcm) },
    close: () => ws.close(),
  }
}

export const GROUPS = ['Orders', 'Subscriptions', 'Returns and refunds', 'Sales']
export const ALL_TOOLS = [
  'get_orders', 'search_policy', 'update_address', 'create_return', 'skip_subscription', 'pause_subscription', 'cancel_subscription', 'add_to_next_box',
  'refund_order', 'send_replacement', 'create_cod_order', 'send_payment_link', 'send_otp', 'verify_otp', 'send_followup', 'create_ticket', 'handoff_to_human',
]
