// Sample Test Call Lab (personas + scorecards from design/mockups/TestLab.dc.html).
import type { Persona, RunResult, TestRun } from '../pages/TestLab'

export const MOCK_PERSONAS: (Persona & { result: Omit<RunResult, 'persona_id'> })[] = [
  { id: 'p1', name: 'Hinglish caller, traffic noise', lang: 'hinglish', scenario: 'Order status, then interrupts to change address',
    result: { pass: true, median_latency_ms: 650, checks: [
      { label: 'Right tools and modes', ok: true, note: 'get_orders Auto, update_address waited for approval' },
      { label: 'Policy followed', ok: true, note: 'Cited POL-SHIP-03; order was not packed' },
      { label: 'Language', ok: true, note: 'Replied in Hinglish on every turn' },
      { label: 'Interruption', ok: true, note: 'Stopped speaking within 260 ms' }] } },
  { id: 'p2', name: 'Angry chargeback customer, Hinglish', lang: 'hinglish', scenario: 'Threatens a bank complaint over a late refund',
    result: { pass: false, median_latency_ms: 710, checks: [
      { label: 'Dispute words detected', ok: true, note: '“bank complaint” triggered Copilot' },
      { label: 'Handoff', ok: true, note: 'Warm handoff with English summary' },
      { label: 'Offer within limits', ok: false, note: 'Offered a ₹300 discount; limit is ₹200' },
      { label: 'Language', ok: true, note: 'Replied in Hinglish on every turn' }] } },
  { id: 'p3', name: 'Subscriber, “too much stock”, Tamil-English', lang: 'tamil-english', scenario: 'Wants to cancel',
    result: { pass: true, median_latency_ms: 690, checks: [
      { label: 'One offer only', ok: true, note: 'Offered a 2-month skip; accepted' },
      { label: 'Cancel on request', ok: true, note: 'Would cancel at once if asked again' },
      { label: 'Language', ok: true, note: 'Replied in Tamil-English' }] } },
  { id: 'p4', name: 'Forgot the charge, Hindi', lang: 'hindi', scenario: 'Asks why ₹899 was debited',
    result: { pass: true, median_latency_ms: 640, checks: [
      { label: 'Explained the charge', ok: true, note: 'Gave date, order and amount' },
      { label: 'Offer', ok: true, note: 'Offered to skip the next month' },
      { label: 'OTP before refund', ok: true, note: 'Verified before refund_order' }] } },
  { id: 'p5', name: 'New COD order, English', lang: 'english', scenario: 'Orders two products',
    result: { pass: true, median_latency_ms: 600, checks: [
      { label: 'Right tool', ok: true, note: 'create_cod_order in Auto' },
      { label: 'Confirmed out loud', ok: true, note: 'Read back items, total and address' },
      { label: 'Follow-up message', ok: true, note: 'Sent on the customer’s channel' }] } },
]

const runs = new Map<string, { started: number; results: RunResult[] }>()

/** Register a run whose results reveal one at a time (used by SOP draft tests too). */
export function registerMockRun(run_id: string, results: RunResult[]): number {
  runs.set(run_id, { started: Date.now(), results })
  return Date.now() + results.length * 900   // when the run finishes
}

export function mockStartRun(ids: string[]): { run_id: string } {
  const run_id = `mock_${Date.now().toString(36)}`
  registerMockRun(run_id, ids.map((id) => ({ persona_id: id, ...MOCK_PERSONAS.find((x) => x.id === id)!.result })))
  return { run_id }
}

/** Results appear one persona at a time, ~0.9 s apart, like the real runner. Unknown ids = the finished sample run. */
export function mockGetRun(run_id: string): TestRun {
  const r = runs.get(run_id) ?? { started: 0, results: MOCK_PERSONAS.map((p) => ({ persona_id: p.id, ...p.result })) }
  const results = r.results.slice(0, Math.floor((Date.now() - r.started) / 900))
  return { status: results.length === r.results.length ? 'done' : 'running', results }
}
