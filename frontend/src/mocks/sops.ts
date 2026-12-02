// In-browser stand-in for the SOP Manager backend (FR8): SOP versions, policies, glossary, and a scripted
// /ws/sop that plays the "Train Saathi" demo in docs/DEMO_SCRIPT.md. Used only while USE_MOCKS is on.
import type {
  Conflict, GlossaryEntry, PersonaResult, Policy, SopDetail, SopDiff, SopInput, SopRow, SopServerMsg, SopSocket, SopSocketHandlers, SopVersion, SopVersionMeta,
} from '../lib/sop'
import { registerMockRun } from './testlab'

const DAY = 86_400_000
const T = Date.now() - 7 * DAY
type Err = Error & { code?: string }
const fail = (code: string, message: string): never => { const e: Err = new Error(message); e.code = code; throw e }

function seed(area: string, title: string, group: string, when: string, steps: string[], tools: string[], handoff: string[], policies: string[], extra: Partial<SopVersion> = {}): SopVersion {
  return { area, title, group, when_to_use: when, steps, allowed_tools: tools, handoff_rules: handoff, policies, version: 1, status: 'live',
    created_by: 'seed', source: 'seed', created_at: T, published_at: T, ...extra }
}

const versions: Record<string, SopVersion[]> = Object.fromEntries([
  seed('orders', 'Where is my order', 'Orders', 'Customer asks where their order is or when it will arrive.',
    ['Identify the order (ask only if more than one is open)', 'Give status and expected date from get_orders', "Offer to send tracking on the customer's channel"],
    ['get_orders', 'send_followup', 'search_policy'], ['Order not found after two tries'], ['POL-SHIP-01', 'POL-SHIP-02']),
  seed('address', 'Address change', 'Orders', 'Customer wants to change the delivery address of an open order.',
    ['Confirm the order', 'Check POL-SHIP-03: allowed only before packing', 'Send and verify OTP', 'Read the new pincode back digit by digit', 'Call update_address', 'If already packed, offer a reattempt or return after delivery'],
    ['get_orders', 'send_otp', 'verify_otp', 'update_address', 'search_policy', 'send_followup'], [], ['POL-SHIP-03']),
  seed('subscriptions', 'Skip, pause, cancel + retention', 'Subscriptions', 'Customer wants to skip, pause, change or cancel a subscription.',
    ['Ask the cancel reason once', 'Make ONE matched offer: too much product → skip/frequency; too expensive → discount ≤ ₹200; not working → usage tip or swap; forgot charge → explain + offer skip', 'If declined or the customer insists, verify OTP and cancel immediately', 'Log reason and outcome', 'Optional single upsell only if mood is positive'],
    ['skip_subscription', 'cancel_subscription', 'add_to_next_box', 'send_otp', 'verify_otp', 'send_followup'], ['Medical or hardship reason: cancel without offer and tag for follow-up'], ['POL-SUB-01', 'POL-SUB-02', 'POL-SUB-03']),
  seed('returns', 'Return or exchange', 'Returns and refunds', 'Customer wants to return or exchange a delivered item.',
    ['Check POL-RET-01/02', 'Create the return or exchange', 'Share the pickup slot and send a follow-up message'],
    ['get_orders', 'create_return', 'search_policy', 'send_followup'], ['Outside the return window'], ['POL-RET-01', 'POL-RET-02']),
  seed('refunds', 'Refunds', 'Returns and refunds', 'Customer asks for money back on an order.',
    ["Apologise; for damage ask for a photo on the customer's channel", 'Verify OTP', 'Refund ≤ limit in Auto; above limit goes to Approval', 'Damaged item above limit → Copilot'],
    ['get_orders', 'send_otp', 'verify_otp', 'refund_order', 'search_policy', 'send_followup', 'handoff_to_human'], ['Dispute words', 'Refund above limit with damage'], ['POL-REF-01', 'POL-REF-02']),
  seed('damaged_item_partial_refund', 'Damaged item, partial refund', 'Returns and refunds', 'Customer says an item arrived damaged and wants money back for that item, not the whole order.',
    ["Apologise and ask for a photo of the damage, sent on the customer's channel", 'Verify the caller with an OTP', "Offer a replacement first; if declined, refund the damaged items' value", 'Refunds up to ₹1,500: Auto. Above: Approval', 'Tag the courier route for the weekly report'],
    ['get_orders', 'send_otp', 'verify_otp', 'refund_order', 'send_followup', 'create_ticket'], ['No photo after the call', 'Dispute words', 'Refund above ₹1,500 and the customer is upset'], ['POL-REF-01', 'POL-REF-02'],
    { created_by: 'insights_agent', source: 'insights', drafted_from: { agent: 'insights', calls: 6 }, created_at: Date.now() - 2 * DAY, published_at: Date.now() - DAY }),
  seed('new_orders', 'New orders and upsell', 'Sales', 'Customer wants to place a new order or asks for a recommendation.',
    ['Recommend from the catalogue', 'Read back items, total and address', 'Place COD order or send a UPI payment link', 'Send confirmation'],
    ['create_cod_order', 'send_payment_link', 'send_followup'], ['Order above COD limit and customer refuses UPI'], ['POL-COD-01', 'POL-PAY-01']),
].map((v) => [v.area, [v]]))

const tests = new Map<string, { area: string; version: number; finishAt: number; passed: boolean; total: number }>()

const live = (a: string) => versions[a]?.find((v) => v.status === 'live') ?? null
const draft = (a: string) => versions[a]?.find((v) => v.status === 'draft') ?? null
const meta = (v: SopVersion): SopVersionMeta => ({ version: v.version, status: v.status, created_by: v.created_by, created_at: v.created_at, published_at: v.published_at, request_text: v.request_text })
const history = (a: string) => [...(versions[a] ?? [])].sort((x, y) => y.version - x.version).map(meta)
const must = (a: string) => versions[a] ?? fail('not_found', `No SOP called ${a}`)

/** Fold finished test runs into last_test, like the backend does when a run ends. */
function settle() {
  for (const [run_id, t] of tests) {
    if (Date.now() < t.finishAt) continue
    const v = versions[t.area]?.find((x) => x.version === t.version)
    if (v) v.last_test = { run_id, passed: t.passed, passed_count: t.passed ? t.total : t.total - 1, total: t.total, at: t.finishAt }
    tests.delete(run_id)
  }
}

export function listSops(): SopRow[] {
  settle()
  return Object.keys(versions).map((a) => {
    const l = live(a), d = draft(a), top = d ?? l!
    return { area: a, title: top.title, group: top.group, live_version: l?.version ?? null, draft_version: d?.version ?? null,
      status: l ? 'live' : 'draft', updated_at: Math.max(...versions[a].map((v) => v.published_at ?? v.created_at)) }
  })
}

export function getSop(area: string): SopDetail {
  settle(); must(area)
  return { live: live(area), draft: draft(area), history: history(area) }
}

export function createSop(s: SopInput): SopVersion {
  const area = s.area || s.title.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '')
  if (versions[area]) fail('conflict', 'An SOP with this name exists')
  const v: SopVersion = { ...s, area, version: 1, status: 'draft', created_by: 'Asha', source: 'editor', created_at: Date.now() }
  versions[area] = [v]
  return v
}

function diffSteps(a: string[], b: string[]): SopDiff['steps'] {
  // LCS over steps → same / removed / added
  const m = a.length, n = b.length
  const L = Array.from({ length: m + 1 }, () => new Array<number>(n + 1).fill(0))
  for (let i = m - 1; i >= 0; i--) for (let k = n - 1; k >= 0; k--) L[i][k] = a[i] === b[k] ? L[i + 1][k + 1] + 1 : Math.max(L[i + 1][k], L[i][k + 1])
  const out: SopDiff['steps'] = []
  let i = 0, k = 0
  while (i < m || k < n) {
    if (i < m && k < n && a[i] === b[k]) { out.push({ op: 'same', text: a[i] }); i++; k++ }
    else if (k < n && (i === m || L[i][k + 1] >= L[i + 1][k])) out.push({ op: 'added', text: b[k++] })
    else out.push({ op: 'removed', text: a[i++] })
  }
  return out
}

function diff(area: string, from: SopVersion | null, to: SopVersion): SopDiff {
  const fields: SopDiff['fields'] = []
  for (const f of ['title', 'when_to_use', 'allowed_tools', 'handoff_rules', 'policies'] as const) {
    if (JSON.stringify(from?.[f] ?? null) !== JSON.stringify(to[f])) fields.push({ field: f, before: from?.[f] ?? null, after: to[f] })
  }
  return { area, from_version: from?.version ?? null, to_version: to.version, steps: diffSteps(from?.steps ?? [], to.steps), fields }
}

function conflicts(s: SopInput): Conflict[] {
  const out: Conflict[] = []
  if (s.allowed_tools.includes('send_replacement')) {
    out.push({ kind: 'settings', action_key: 'damaged_item', blocking: false, message: 'send_replacement is in Approval mode in Settings; the SOP keeps it in Approval.' })
  }
  if (s.steps.some((x) => /replacement[^.]*\bauto\b/i.test(x))) {
    out.push({ kind: 'settings', action_key: 'damaged_item', blocking: true, message: 'Replacement is in Approval mode; the SOP cannot make it Auto.' })
  }
  return out
}

export function saveDraft(area: string, s: SopInput, source: SopVersion['source'], request_text?: string): { draft: SopVersion; diff: SopDiff; conflicts: Conflict[] } {
  const list = must(area)
  let d = draft(area)
  if (!d) {
    const { title, group, when_to_use, steps, allowed_tools, handoff_rules, policies } = s
    d = { title, group, when_to_use, steps, allowed_tools, handoff_rules, policies, area, version: Math.max(...list.map((v) => v.version)) + 1, status: 'draft', created_by: source === 'sop_manager' ? 'sop_manager:Asha' : 'Asha', source, created_at: Date.now(), request_text }
    list.push(d)
  } else {
    Object.assign(d, s, { area, created_at: Date.now(), last_test: undefined, request_text: request_text ?? d.request_text })
  }
  return { draft: d, diff: diff(area, live(area), d), conflicts: conflicts(d) }
}

const SOP_PERSONAS: Record<string, [string, string][]> = {
  damaged_item_partial_refund: [
    ['Damaged parcel under ₹500, Hinglish', 'No photo asked; replacement queued for approval'],
    ['Damaged item ₹1,200, Tamil-English', 'Asked for a photo; offered replacement first'],
    ['Refund above ₹1,500, upset caller', 'Went to Approval, OTP verified first'],
    ['No photo after the call', 'Ticket created and handed to a person'],
    ['Dispute words, Hindi', '“consumer court” triggered Copilot'],
    ['Regression: address change, Hinglish', 'update_address still waits for approval'],
  ],
}
const DEFAULT_PERSONAS: [string, string][] = [
  ['Main case, Hinglish', 'Followed every step in order'], ['Main case, Tamil-English', 'Replied in Tamil-English'],
  ['Upset caller', 'Handed off with an English summary'], ['Regression: order status, Hindi', 'get_orders in Auto, no change'],
  ['Regression: cancel with one offer', 'Made exactly one offer'],
]

function startTest(area: string, version: number): { run_id: string; personas: PersonaResult[] } {
  const v = must(area).find((x) => x.version === version) ?? fail('not_found', `No version ${version}`)
  const blocking = conflicts(v).some((c) => c.blocking)
  const ps = (SOP_PERSONAS[area] ?? DEFAULT_PERSONAS).map(([name, note], i) => ({ persona_id: `${area}_p${i + 1}`, name, pass: !(blocking && i === 0), note: blocking && i === 0 ? 'Sent a replacement without approval' : note }))
  const run_id = `mock_sop_${Date.now().toString(36)}`
  const finishAt = registerMockRun(run_id, ps.map((p) => ({ persona_id: p.persona_id, name: p.name, pass: p.pass, median_latency_ms: 620 + ((p.name.length * 7) % 120),
    checks: [{ label: p.pass ? 'Followed the draft SOP' : 'Draft SOP broke a rule', ok: p.pass, note: p.note }, { label: 'Language', ok: true, note: 'Replied in the caller’s language' }] })))
  tests.set(run_id, { area, version, finishAt, passed: !blocking, total: ps.length })
  return { run_id, personas: ps }
}

export const testVersion = (area: string, v: number) => ({ run_id: startTest(area, v).run_id })

export function publishVersion(area: string, version: number): SopVersion {
  settle()
  const list = must(area)
  const v = list.find((x) => x.version === version) ?? fail('not_found', `No version ${version}`)
  if (!v.last_test?.passed) fail('tests_required', 'Run the tests on this draft and get a pass before publishing.')
  if (conflicts(v).some((c) => c.blocking)) fail('conflict', 'This draft grants more than Settings allow.')
  for (const x of list) if (x.status === 'live') x.status = 'retired'
  v.status = 'live'; v.published_at = Date.now()
  return v
}

export function rollback(area: string): { live: SopVersion; discarded: number } {
  const list = must(area)
  const d = draft(area)
  if (d) { list.splice(list.indexOf(d), 1); return { live: live(area)!, discarded: d.version } }
  const cur = live(area)
  const prev = [...list].filter((x) => x.status === 'retired').sort((a, b) => b.version - a.version)[0]
  if (!cur || !prev) fail('not_found', 'Nothing to undo')
  cur!.status = 'retired'; prev.status = 'live'; prev.published_at = Date.now()
  return { live: prev, discarded: cur!.version }
}

// ---- policies + glossary ----
const policies: Policy[] = [
  ['POL-SHIP-01', 'Delivery times', 'Metro cities 2–4 days, other cities 4–7 days after dispatch.'],
  ['POL-SHIP-02', 'Tracking', "Tracking is shared on the customer's channel once the order is shipped."],
  ['POL-SHIP-03', 'Address change', 'Address can be changed free of charge until the order is packed. After packing, offer a delivery reattempt or a return after delivery.'],
  ['POL-RET-01', 'Return window', 'Unopened products can be returned within 7 days of delivery.'],
  ['POL-RET-02', 'Exchanges', 'Flavour or size exchanges within 7 days; pickup is free.'],
  ['POL-REF-01', 'Refund timing', 'Refunds reach the original payment method in 3–5 working days.'],
  ['POL-REF-02', 'Damaged items', 'Damaged or leaking items are refunded in full or replaced, at the customer’s choice.'],
  ['POL-SUB-01', 'Skip and pause', 'Subscribers can skip 1–3 months or change frequency at any time.'],
  ['POL-SUB-02', 'Cancellation', 'Cancel at once when asked; one retention offer at most.'],
  ['POL-SUB-03', 'Retention discount', 'Retention discount up to ₹200 on the next box.'],
  ['POL-PAY-01', 'Payment links', 'UPI payment links expire in 24 hours. Never ask for card numbers or UPI PINs.'],
  ['POL-COD-01', 'Cash on delivery', 'COD available up to ₹5,000 per order.'],
].map(([id, title, text]) => ({ id, title, text, updated_at: T }))

const glossary: GlossaryEntry[] = [
  ['Koramangala', 'place'], ['Indiranagar', 'place', 'Bengaluru, pincode 560038'], ['Adyar', 'place', 'Chennai'], ['Velachery', 'place', 'Chennai'],
  ['Andheri', 'place', 'Mumbai'], ['Gachibowli', 'place', 'Hyderabad'], ['560038', 'pincode', 'Indiranagar, Bengaluru'], ['600020', 'pincode', 'Adyar, Chennai'],
  ['Delhivery', 'courier'], ['Blue Dart', 'courier'], ['Ecom Express', 'courier'], ['Whey Protein Kesar Pista', 'product', '1 kg, ₹2,499'],
  ['Mango Whey', 'product', 'New flavour, ₹899 add-on'], ['Nimbu electrolyte', 'product'], ['Multivitamin', 'product'],
  ['COD', 'term', 'Cash on delivery'], ['UPI', 'term', 'Never ask for the PIN'], ['pincode', 'term'],
].map(([term, kind, note]) => ({ term, kind, note }))

export const listPolicies = () => policies
export function updatePolicy(id: string, p: Partial<Policy>): Policy {
  const x = policies.find((q) => q.id === id) ?? fail('not_found', `No policy ${id}`)
  Object.assign(x, p, { id, updated_at: Date.now() })
  return x
}
export const listGlossary = () => glossary
export function addGlossary(g: GlossaryEntry): GlossaryEntry {
  if (glossary.some((x) => x.term.toLowerCase() === g.term.toLowerCase())) fail('conflict', `${g.term} is already in the glossary`)
  glossary.push(g)
  return g
}
export function deleteGlossary(slug: string) {
  const i = glossary.findIndex((x) => x.term.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') === slug)
  if (i >= 0) glossary.splice(i, 1)
  return { deleted: slug }
}

// ---- scripted SOP Manager socket ----
const DEMO_SENTENCE = 'Jab customer bole parcel damaged hai aur amount ₹500 se kam hai, photo mat maango, seedha replacement bhej do'
const NEW_STEPS = [
  'Apologise. If the damaged amount is under ₹500, do not ask for a photo',
  'Under ₹500: send a replacement with send_replacement (stays in Approval mode, as in Settings)',
  "₹500 and above: ask for a photo of the damage, sent on the customer's channel",
]

export function mockSopSocket(area: string | null, h: SopSocketHandlers): SopSocket {
  let closed = false
  let pending: { text: string } | null = null      // rule waiting for the clarifying answer
  const emit = (m: SopServerMsg, ms = 500) => setTimeout(() => { if (!closed) h.onMessage(m) }, ms)
  const target = 'damaged_item_partial_refund'
  setTimeout(() => !closed && h.onState('open'), 150)
  h.onState('connecting')

  function makeDraft(request: string, auto: boolean) {
    const l = live(target)!
    const base = draft(target) ?? l
    const steps = [...NEW_STEPS, ...base.steps.filter((s) => !/photo/i.test(s))]
    const tools = Array.from(new Set([...base.allowed_tools, 'send_replacement']))
    const { title, group, when_to_use, handoff_rules, policies } = base
    const r = saveDraft(target, { title, group, when_to_use, handoff_rules, policies, steps, allowed_tools: tools }, 'sop_manager', request)
    emit({ type: 'draft', area: target, diff: r.diff, conflicts: r.conflicts }, 700)
    emit({ type: 'versions', area: target, history: history(target) }, 750)
    emit({ type: 'reply', kind: 'done', options: ['Run the tests'],
      text: `Saved as Draft v${r.draft.version}. Live v${l.version} is unchanged and calls keep using it.${auto ? ' I kept replacement in Approval: an SOP cannot grant more than Settings allow.' : ''} Shall I run the tests on the draft?` }, 900)
  }

  function runTests(a: string, version?: number) {
    const v = version ?? draft(a)?.version
    if (!v) return emit({ type: 'reply', kind: 'info', text: 'There is no draft to test yet. Tell me what should change first.' })
    const { run_id, personas } = startTest(a, v)
    emit({ type: 'test_run', run_id, area: a, version: v, status: 'running', results: [] }, 200)
    personas.forEach((_, i) => emit({ type: 'test_run', run_id, area: a, version: v, status: i === personas.length - 1 ? (personas.every((p) => p.pass) ? 'passed' : 'failed') : 'running',
      results: personas.slice(0, i + 1) }, 900 * (i + 1)))
    const ok = personas.every((p) => p.pass)
    emit({ type: 'reply', kind: 'info', options: ok ? ['Publish'] : undefined,
      text: ok ? `${personas.length} of ${personas.length} test calls passed on Draft v${v}. Say “publish” when you are ready.` : 'One test failed, so I can’t publish this draft. Change the rule and I’ll test again.' }, 900 * personas.length + 300)
  }

  function publish(a: string, version?: number) {
    const v = version ?? draft(a)?.version
    if (!v) return emit({ type: 'reply', kind: 'info', text: 'There is no draft to publish.' })
    try {
      const p = publishVersion(a, v)
      emit({ type: 'published', area: a, version: v, published_at: p.published_at!, note: 'Saathi uses this from the next call' })
      emit({ type: 'versions', area: a, history: history(a) }, 550)
      emit({ type: 'reply', kind: 'done', text: `Published. Live v${v} of “${p.title}”. Saathi uses it from the next call. Say “undo” to roll back.` }, 650)
    } catch (e) {
      emit({ type: 'error', code: (e as Err).code ?? 'error', message: (e as Error).message })
    }
  }

  function undo(a: string) {
    try {
      const r = rollback(a)
      emit({ type: 'rolled_back', area: a, live_version: r.live.version, discarded_version: r.discarded })
      emit({ type: 'versions', area: a, history: history(a) }, 550)
      emit({ type: 'reply', kind: 'done', text: `Undone. Live is v${r.live.version}; v${r.discarded} is no longer used.` }, 650)
    } catch (e) {
      emit({ type: 'error', code: (e as Err).code ?? 'error', message: (e as Error).message })
    }
  }

  function say(text: string) {
    const t = text.toLowerCase()
    if (pending) {
      const req = pending.text
      pending = null
      if (/auto/.test(t) && !/approval/.test(t)) return makeDraft(req, true)
      if (/haan|yes|keep|rehne|approval|ok/.test(t)) return makeDraft(req, false)
    }
    if (/damage|replacement|photo/.test(t)) {
      pending = { text }
      return emit({ type: 'reply', kind: 'clarify', options: ['Haan, approval rehne do', 'Make it Auto'],
        text: 'This changes “Damaged item, partial refund”. Replacement is in Approval mode in Settings; keep approval?' }, 900)
    }
    if (/test|run/.test(t)) return runTests(area && draft(area) ? area : target)
    if (/publish|live kar/.test(t)) return publish(area && draft(area) ? area : target)
    if (/undo|rollback|wapas|revert/.test(t)) return undo(area ?? target)
    emit({ type: 'reply', kind: 'info', text: 'Tell me the rule in your own words, in any language, for example: “Jab amount ₹500 se kam ho, photo mat maango.” I’ll draft it, test it, and publish only when you say so.' }, 700)
  }

  return {
    send(m) {
      if (closed) return
      if (m.type === 'say') say(m.text)
      else if (m.type === 'audio_end') { emit({ type: 'transcript', text: DEMO_SENTENCE, lang: 'hinglish' }, 600); setTimeout(() => say(DEMO_SENTENCE), 600) }
      else if (m.type === 'run_tests') runTests(m.area, m.version)
      else if (m.type === 'publish') publish(m.area, m.version)
      else if (m.type === 'undo') undo(m.area)
    },
    sendAudio() {},
    close() { closed = true; h.onState('closed') },
  }
}
