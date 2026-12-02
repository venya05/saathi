// SOP Manager (FR8) client: shapes, REST and the /ws/sop chat socket. Mirrors docs/API.md sections 3b and 4.
import { mockable, USE_MOCKS } from './mock'
import { wsUrl } from './ws'
import * as M from '../mocks/sops'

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
}
export type SopVersionMeta = Pick<SopVersion, 'version' | 'status' | 'created_by' | 'created_at' | 'published_at' | 'request_text'>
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
  | { type: 'published'; area: string; version: number; published_at: number; note?: string }
  | { type: 'rolled_back'; area: string; live_version: number; discarded_version: number }
  | { type: 'versions'; area: string; history: SopVersionMeta[] }
  | { type: 'error'; req?: string; code: string; message: string }
export type SopClientMsg =
  | { type: 'say'; text: string }
  | { type: 'audio_end' }
  | { type: 'run_tests'; area: string; version: number }
  | { type: 'publish'; area: string; version: number }
  | { type: 'undo'; area: string }

// ---- who is acting (prototype: no auth, role travels in a header) ----
export type SopRole = 'agent' | 'manager'
export const getRole = (): SopRole => (localStorage.getItem('saathi.role') === 'manager' ? 'manager' : 'agent')
export const setRole = (r: SopRole) => localStorage.setItem('saathi.role', r)
export const getName = (): string => localStorage.getItem('saathi.name') || 'Asha'

const j = (method: string, body?: unknown): RequestInit => ({
  method, body: body === undefined ? undefined : JSON.stringify(body),
  headers: { 'Content-Type': 'application/json', 'X-Saathi-Role': getRole() },
})
const enc = encodeURIComponent

// ---- REST ----
export const listSops = () => mockable<SopRow[]>('/api/sops', M.listSops)
export const getSop = (area: string) => mockable<SopDetail>(`/api/sops/${enc(area)}`, () => M.getSop(area))
export const createSop = (s: SopInput) => mockable<SopVersion>('/api/sops', () => M.createSop(s), j('POST', s))
export const saveDraft = (area: string, s: SopInput) =>
  mockable<{ draft: SopVersion; diff: SopDiff; conflicts: Conflict[] }>(`/api/sops/${enc(area)}/draft`, () => M.saveDraft(area, s, 'editor'), j('PUT', s))
export const testVersion = (area: string, v: number) => mockable<{ run_id: string }>(`/api/sops/${enc(area)}/versions/${v}/test`, () => M.testVersion(area, v), j('POST', {}))
export const publishVersion = (area: string, v: number) => mockable<SopVersion>(`/api/sops/${enc(area)}/versions/${v}/publish`, () => M.publishVersion(area, v), j('POST', {}))
export const rollback = (area: string) => mockable<{ live: SopVersion }>(`/api/sops/${enc(area)}/rollback`, () => M.rollback(area), j('POST', {}))
export const listPolicies = () => mockable<Policy[]>('/api/policies', M.listPolicies)
export const updatePolicy = (id: string, p: Partial<Policy>) => mockable<Policy>(`/api/policies/${enc(id)}`, () => M.updatePolicy(id, p), j('PUT', p))
export const listGlossary = () => mockable<GlossaryEntry[]>('/api/glossary', M.listGlossary)
export const addGlossary = (g: GlossaryEntry) => mockable<GlossaryEntry>('/api/glossary', () => M.addGlossary(g), j('POST', g))
export const deleteGlossary = (slug: string) => mockable<{ deleted: string }>(`/api/glossary/${enc(slug)}`, () => M.deleteGlossary(slug), j('DELETE'))
export const slugify = (g: GlossaryEntry) => g.slug ?? g.term.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')

// ---- chat socket ----
export type SopSocket = { send: (m: SopClientMsg) => void; sendAudio: (pcm: ArrayBuffer) => void; close: () => void }
export type SopSocketHandlers = { onMessage: (m: SopServerMsg) => void; onState: (s: 'connecting' | 'open' | 'closed') => void }

/** Opens /ws/sop (or the scripted mock). Reconnects are left to the caller (re-mount). */
export function connectSop(area: string | null, h: SopSocketHandlers): SopSocket {
  if (USE_MOCKS) return M.mockSopSocket(area, h)
  const q = new URLSearchParams({ by: getName(), role: getRole() })
  if (area) q.set('area', area)
  h.onState('connecting')
  const ws = new WebSocket(wsUrl(`/ws/sop?${q}`))
  ws.binaryType = 'arraybuffer'
  let n = 0
  ws.onopen = () => h.onState('open')
  ws.onclose = () => h.onState('closed')
  ws.onmessage = (e) => { if (typeof e.data === 'string') h.onMessage(JSON.parse(e.data) as SopServerMsg) }
  return {
    send: (m) => { if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ ...m, req: `r${++n}` })) },
    sendAudio: (pcm) => { if (ws.readyState === WebSocket.OPEN) ws.send(pcm) },
    close: () => ws.close(),
  }
}

export const GROUPS = ['Orders', 'Subscriptions', 'Returns and refunds', 'Sales']
export const ALL_TOOLS = [
  'get_orders', 'search_policy', 'update_address', 'create_return', 'skip_subscription', 'cancel_subscription', 'add_to_next_box',
  'refund_order', 'send_replacement', 'create_cod_order', 'send_payment_link', 'send_otp', 'verify_otp', 'send_followup', 'create_ticket', 'handoff_to_human',
]
