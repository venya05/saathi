// Scripted stand-in for /ws/console: plays Call 1 (Ramesh) and Call 2 (Priya) from docs/DEMO_SCRIPT.md.
// Used by useConsole() only while USE_MOCKS is on AND the backend socket can't be reached.
// One instance per tab, shared by Console and Copilot, so moving between pages keeps the story (like the
// real backend, a new subscriber gets a snapshot and then the replay of every event so far).
import type { Ack } from '../lib/console'
import type { Approval, AuditEntry, CallSummary, ConsoleClientMsg, ConsoleServerMsg, Mode, ToolCall } from '../lib/ws'

type Listener = (m: ConsoleServerMsg) => void
const ID = 'saathi-voice@nutripunch'
const R = 'mock_ramesh'
const P = 'mock_priya'

const log: ConsoleServerMsg[] = []
const listeners = new Set<Listener>()
const calls: Record<string, CallSummary> = {}
let started = false
let tick = 0
const now = () => Date.now()

function emit(m: ConsoleServerMsg) {
  log.push(m)
  for (const l of listeners) l(m)
}
const after = (ms: number, fn: () => void) => setTimeout(fn, ms)
/** Run steps one after another; each step's number is the pause before it, in ms. */
function play(steps: [number, () => void][]) {
  let t = 0
  for (const [d, fn] of steps) { t += d; after(t, fn) }
}

function update(id: string, patch: Partial<CallSummary>) {
  calls[id] = { ...calls[id], ...patch }
  emit({ type: 'call_updated', call: calls[id] })
}
function turn(id: string, turn_id: string, role: 'customer' | 'agent' | 'system' | 'human', text: string, text_en: string | undefined, lang: string, extra: { latency_ms?: number; interrupted?: boolean } = {}) {
  emit({ type: 'transcript', call_id: id, turn_id, role, text, text_en, lang, partial: false, ts: now(), ...extra })
}
function tool(id: string, tc: Partial<ToolCall> & { id: string; tool: string; mode: Mode; status: ToolCall['status'] }) {
  emit({ type: 'tool_call', call_id: id, turn_id: '', args: {}, agent_identity: ID, ts: now(), ...tc })
}
function audit(id: string, t: string, mode: Mode, decision: AuditEntry['decision'], reason: string) {
  emit({ type: 'audit', entry: { ts: now(), call_id: id, tool: t, mode, decision, reason, agent_identity: ID, args_hash: (++tick).toString(16).padStart(8, 'a') } })
}

const RAMESH_APPROVAL: Approval = {
  approval_id: 'mock_ap1', call_id: R, tool: 'update_address', args: { order_id: '4417', pincode: '560038' },
  title: 'Update address', from: 'Koramangala 560034', to: 'Indiranagar 560038', facts: ['Order #4417 · Not packed'],
  checks: [{ label: 'OTP verified in this call', ok: true }, { label: 'POL-SHIP-03 allows this', ok: true }], created_at: 0, status: 'pending',
}

function start() {
  started = true
  const t0 = now()
  calls[R] = {
    call_id: R, customer_id: 'c01', name: 'Ramesh Kumar', phone_masked: '+91 98XXX XX210', lang: 'hinglish', reason: 'Order #4417', state: 'autopilot',
    pending_approvals: 0, otp_verified: false, mood: 'neutral', dispute_risk: 'low', started_at: t0 - 20_000, median_latency_ms: 600,
    customer: { ltv_inr: 12800, channel: 'whatsapp', subscriptions: ['Protein subscription'] }, copilot: null,
  }
  calls[P] = {
    call_id: P, customer_id: 'c02', name: 'Priya Iyer', phone_masked: '+91 94XXX XX031', lang: 'tamil-english', reason: 'Subscription', state: 'autopilot',
    pending_approvals: 0, otp_verified: false, mood: 'neutral', dispute_risk: 'low', started_at: t0 - 4_000, median_latency_ms: 690,
    customer: { ltv_inr: 18400, channel: 'whatsapp', subscriptions: ['Protein subscription ₹899/month'] }, copilot: null,
  }

  // ---- Call 1: Ramesh, Hinglish. Ends waiting on the supervisor's Approve.
  play([
    [0, () => emit({ type: 'call_started', call: calls[R] })],
    [100, () => emit({ type: 'memory', call_id: R, source: 'Memory Bank', source_code: 'memory_bank', items: ['Prefers Hinglish', '3 orders', 'Last call 12 Nov about a late delivery'] })],
    [300, () => turn(R, 'r1', 'agent', 'Namaste Ramesh ji. Yeh call record ho rahi hai, aur main NutriPunch ki AI assistant Saathi hoon. Boliye, kya madad karun?',
      'Namaste Ramesh. This call is recorded, and I am Saathi, NutriPunch’s AI assistant. How can I help?', 'hinglish')],
    [1800, () => turn(R, 'r2', 'customer', 'Mera order kab aayega?', 'When will my order arrive?', 'hinglish')],
    [400, () => { tool(R, { id: 'rt1', turn_id: 'r2', tool: 'get_orders', mode: 'auto', status: 'done', summary: '#4417 · shipped' }); audit(R, 'get_orders', 'auto', 'allowed', 'auto mode') }],
    [600, () => turn(R, 'r3', 'agent', 'Aapka order #4417 kal shaam tak deliver ho jayega, aur', 'Your order #4417 will be delivered by tomorrow evening, and', 'hinglish', { latency_ms: 610, interrupted: true })],
    [1500, () => turn(R, 'r4', 'customer', 'Wait, address change karna hai. Indiranagar shift ho gaya.', 'Wait, I need to change the address. I moved to Indiranagar.', 'hinglish')],
    [500, () => { tool(R, { id: 'rt2', turn_id: 'r4', tool: 'search_policy', mode: 'auto', status: 'done', policy_id: 'POL-SHIP-03', summary: 'address changes allowed before packing' }); audit(R, 'search_policy', 'auto', 'allowed', 'auto mode') }],
    [500, () => { tool(R, { id: 'rt3', turn_id: 'r4', tool: 'send_otp', mode: 'auto', status: 'done', summary: 'sent by SMS' }); emit({ type: 'otp_sent', call_id: R, code_masked: '••••13', channel: 'sms', expires_s: 300 }) }],
    [500, () => turn(R, 'r5', 'agent', 'Aapke phone par ek OTP bheja hai. Please bata dijiye.', 'I have sent an OTP to your phone. Please tell me.', 'hinglish', { latency_ms: 640 })],
    [1800, () => turn(R, 'r6', 'customer', '••••••', 'Reads the OTP', 'hinglish')],
    [400, () => { tool(R, { id: 'rt4', turn_id: 'r6', tool: 'verify_otp', mode: 'auto', status: 'done', summary: 'passed' }); emit({ type: 'otp_status', call_id: R, verified: true }); update(R, { otp_verified: true }) }],
    [400, () => tool(R, { id: 'rt5a', turn_id: 'r6', tool: 'update_address', args: { order_id: '4417', pincode: '560038', confirmed: false }, mode: 'approval', status: 'confirm_first', policy_id: 'POL-SHIP-03', summary: 'Read back Indiranagar, Bengaluru 560038 · waiting for yes' })],
    [1200, () => turn(R, 'r6b', 'customer', 'Haan, sahi hai.', 'Yes, that is right.', 'hinglish')],
    [500, () => {
      tool(R, { id: 'rt5', turn_id: 'r6b', tool: 'update_address', args: { order_id: '4417', pincode: '560038' }, mode: 'approval', status: 'pending_approval', policy_id: 'POL-SHIP-03', summary: 'queued for approval' })
      audit(R, 'update_address', 'approval', 'queued', 'approval mode')
      emit({ type: 'approval_requested', approval: { ...RAMESH_APPROVAL, created_at: now() } })
      update(R, { pending_approvals: 1, reason: 'Address change · #4417' })
    }],
    [300, () => turn(R, 'r7', 'agent', 'Theek hai. Naya address Indiranagar, pincode 560038. Sahi hai? Main abhi update karwa rahi hoon.',
      'Okay. New address Indiranagar, pincode 560038. Is that right? I am getting it updated now.', 'hinglish', { latency_ms: 580 })],
  ])

  // ---- Call 2: Priya, Tamil-English. Ends waiting for a person (Copilot).
  play([
    [600, () => emit({ type: 'call_started', call: calls[P] })],
    [100, () => emit({ type: 'memory', call_id: P, source: 'Memory Bank', source_code: 'memory_bank', items: ['Prefers Tamil-English', 'Subscribed since March', 'Last box: order #3982'] })],
    [300, () => turn(P, 'p1', 'agent', 'Vanakkam Priya. Indha call record aagudhu, naan NutriPunch-oda AI assistant Saathi. Sollunga, enna help venum?',
      'Hello Priya. This call is recorded; I am Saathi, NutriPunch’s AI assistant. Tell me, how can I help?', 'tamil-english')],
    [1800, () => turn(P, 'p2', 'customer', 'Subscription cancel pannunga, too much stock irukku.', 'Please cancel my subscription, I have too much stock.', 'tamil-english')],
    [700, () => turn(P, 'p3', 'agent', 'Cancel panna vendam, 2 months skip pannalaama? Stock mudinjathum automatic-aa resume aagum.',
      'Instead of cancelling, shall I skip 2 months? It resumes automatically after.', 'tamil-english', { latency_ms: 690 })],
    [1800, () => turn(P, 'p4', 'customer', 'Okay, skip pannunga.', 'Okay, skip it.', 'tamil-english')],
    [400, () => { tool(P, { id: 'pt1', turn_id: 'p4', tool: 'skip_subscription', args: { months: 2 }, mode: 'auto', status: 'done', policy_id: 'POL-SUB-01', summary: 'skipped 2 months', value_inr: 1798 }); audit(P, 'skip_subscription', 'auto', 'allowed', 'auto mode'); update(P, { mood: 'positive' }) }],
    [600, () => turn(P, 'p5', 'agent', 'Done Priya, 2 months skip aayiduchu. Pudhu mango flavour next box-la add pannalaama? ₹899 thaan.',
      'Done Priya, 2 months skipped. Shall I add the new mango flavour to your next box? Only ₹899.', 'tamil-english', { latency_ms: 650 })],
    [1600, () => turn(P, 'p6', 'customer', 'Sari, add pannunga.', 'Okay, add it.', 'tamil-english')],
    [400, () => { tool(P, { id: 'pt2', turn_id: 'p6', tool: 'add_to_next_box', args: { sku: 'mango-whey' }, mode: 'auto', status: 'done', summary: 'mango flavour added (one upsell)', value_inr: 899 }); audit(P, 'add_to_next_box', 'auto', 'allowed', 'auto mode') }],
    [1400, () => turn(P, 'p7', 'customer', 'Also, last box damaged-aa vandhuchu, ₹4,000 refund venum.', 'Also, my last box arrived damaged, I want a ₹4,000 refund.', 'tamil-english')],
    [200, () => { emit({ type: 'signals', call_id: P, mood: 'negative', negative_streak: 1, dispute_risk: 'medium', dispute_words: [] }); update(P, { mood: 'negative', dispute_risk: 'medium', reason: 'Refund ₹4,000' }) }],
    [500, () => { tool(P, { id: 'pt3', turn_id: 'p7', tool: 'send_otp', mode: 'auto', status: 'done', summary: 'sent by SMS' }); emit({ type: 'otp_sent', call_id: P, code_masked: '••••58', channel: 'sms', expires_s: 300 }) }],
    [1600, () => turn(P, 'p8', 'customer', '••••••', 'Reads the OTP', 'tamil-english')],
    [400, () => { tool(P, { id: 'pt4', turn_id: 'p8', tool: 'verify_otp', mode: 'auto', status: 'done', summary: 'passed' }); emit({ type: 'otp_status', call_id: P, verified: true }); update(P, { otp_verified: true }) }],
    [500, () => {
      tool(P, { id: 'pt5', turn_id: 'p8', tool: 'refund_order', args: { order_id: '3982', amount_inr: 4000 }, mode: 'copilot', status: 'handed_off', summary: 'refund ₹4,000 above ₹1,500 + damaged item' })
      audit(P, 'refund_order', 'copilot', 'handed_off', 'above refund limit + damaged item')
      update(P, { state: 'copilot', copilot: { phase: 'waiting', trigger: 'refund_above_limit', reason: 'Refund ₹4,000 above ₹1,500 + damaged item', by: null, since: now() } })
      emit({ type: 'copilot_brief', call_id: P, phase: 'waiting', trigger: 'refund_above_limit', summary: 'Refund ₹4,000 above ₹1,500 + damaged item', suggested_reply: '', prepared_action: null })
    }],
    [300, () => turn(P, 'p9', 'agent', 'Oru nimisham Priya, en teammate-kitta connect panren.', 'One moment Priya, I am connecting you to my teammate.', 'tamil-english', { latency_ms: 600 })],
    [900, () => emit({ type: 'copilot_brief', call_id: P, phase: 'waiting', trigger: 'refund_above_limit', ...PRIYA_BRIEF })],
  ])
}

const PRIYA_BRIEF = {
  summary: 'Wanted to cancel; accepted a 2-month skip and added the mango flavour.\nLast box (order #3982) arrived damaged; asks for ₹4,000.\nMood: upset but polite · Dispute risk: medium',
  suggested_reply: 'Romba sorry Priya. Unga ₹4,000 full refund-a original payment-ku ippove approve panren.',
  suggested_reply_en: "I'm sorry about the damaged box, Priya. I'm approving a full refund of ₹4,000 to your original payment method now.",
  suggested_policy: 'POL-REF-02',
  prepared_action: { tool: 'refund_order', args: { order_id: '3982', amount_inr: 4000, method: 'original UPI payment' }, label: 'Refund ₹4,000 · Order #3982' },
}

function endLater(id: string, ms: number, outcome: string, duration_s: number, cost_usd: number) {
  after(ms, () => {
    if (!calls[id]) return
    emit({ type: 'call_ended', call_id: id, outcome, duration_s, cost_usd, median_latency_ms: calls[id].median_latency_ms })
    delete calls[id]
  })
}

const ok: Ack = { ok: true }
const no = (error: string): Ack => ({ ok: false, error })

function handle(m: ConsoleClientMsg): Ack {
  switch (m.type) {
    case 'approve':
    case 'reject': {
      if (m.approval_id !== RAMESH_APPROVAL.approval_id || !calls[R] || calls[R].pending_approvals === 0) return no('approval already resolved')
      const yes = m.type === 'approve'
      emit({ type: 'approval_resolved', approval_id: m.approval_id, call_id: R, decision: yes ? 'approved' : 'rejected', by: 'supervisor' })
      update(R, { pending_approvals: 0 })
      tool(R, { id: 'rt5', turn_id: 'r6b', tool: 'update_address', args: { order_id: '4417', pincode: '560038' }, mode: 'approval', status: yes ? 'approved' : 'rejected', policy_id: 'POL-SHIP-03', summary: yes ? 'Indiranagar 560038' : 'rejected by supervisor' })
      play(yes ? [
        [1200, () => turn(R, 'r8', 'agent', 'Ho gaya, Ramesh ji. Order #4417 ab Indiranagar jayega. Confirmation message bhej diya hai.',
          'Done, Ramesh. Order #4417 will now go to Indiranagar. I have sent a confirmation message.', 'hinglish', { latency_ms: 1200 })],
        [400, () => { tool(R, { id: 'rt6', turn_id: 'r8', tool: 'send_followup', mode: 'auto', status: 'done', summary: 'WhatsApp' }); emit({ type: 'followup', call_id: R, channel: 'whatsapp', ts: now(), text: 'Address updated for order #4417: Indiranagar, Bengaluru 560038. Delivery tomorrow evening.' }) }],
      ] : [
        [1200, () => turn(R, 'r8', 'agent', `Maaf kijiye Ramesh ji, address abhi change nahi ho sakta${'reason' in m && m.reason ? ` (${m.reason})` : ''}. Delivery ke baad return ya reattempt kar sakte hain.`,
          'Sorry Ramesh, the address can’t be changed right now. We can do a return or reattempt after delivery.', 'hinglish', { latency_ms: 900 })],
      ])
      endLater(R, 12_000, 'resolved', 108, 0.011)
      return ok
    }
    case 'whisper':
      if (!calls[m.call_id]) return no('call not found')
      turn(m.call_id, `w${now()}`, 'system', `Whisper to Saathi: ${m.text}`, undefined, 'english')
      return ok
    case 'take_over': {
      const c = calls[m.call_id]
      if (!c) return no('call not found')
      update(m.call_id, { state: 'copilot', copilot: { phase: 'active', trigger: c.copilot?.trigger ?? 'supervisor', reason: c.copilot?.reason ?? 'Supervisor took over', by: m.by ?? 'Asha', since: now() } })
      if (m.call_id === P) emit({ type: 'copilot_brief', call_id: P, phase: 'active', trigger: 'refund_above_limit', ...PRIYA_BRIEF })
      turn(m.call_id, `h${now()}`, 'system', `${m.by ?? 'A teammate'} took over the call. Saathi is listening and translating.`, undefined, 'english')
      return ok
    }
    case 'run_prepared': {
      const c = calls[m.call_id]
      if (!c) return no('call not found')
      if (c.copilot?.phase !== 'active') return no('take over first')
      if (m.call_id !== P) return no('nothing prepared')
      tool(P, { id: 'pt6', turn_id: 'p9', tool: 'refund_order', args: { order_id: '3982', amount_inr: 4000 }, mode: 'copilot', status: 'done', policy_id: 'POL-REF-02', summary: `refunded ₹4,000 by ${m.by ?? 'supervisor'}`, value_inr: 4000 })
      audit(P, 'refund_order', 'copilot', 'allowed', `run by ${m.by ?? 'supervisor'} in Copilot`)
      emit({ type: 'copilot_brief', call_id: P, phase: 'active', trigger: 'refund_above_limit', ...PRIYA_BRIEF, prepared_action: null })
      return ok
    }
    case 'hand_back': {
      const c = calls[m.call_id]
      if (!c) return no('call not found')
      update(m.call_id, { state: 'autopilot', mood: 'positive', copilot: c.copilot && { ...c.copilot, phase: 'handed_back' } })
      turn(m.call_id, `hb${now()}`, 'system', `${m.by ?? 'Teammate'} handed back: ${m.note}`, undefined, 'english')
      if (m.call_id === P) {
        play([
          [900, () => turn(P, 'p10', 'agent', 'Priya, unga ₹4,000 refund approve aayiduchu. Confirmation message anuppirukken.',
            'Priya, your ₹4,000 refund is approved. I have sent you a confirmation message.', 'tamil-english', { latency_ms: 640 })],
          [400, () => { tool(P, { id: 'pt7', turn_id: 'p10', tool: 'send_followup', mode: 'auto', status: 'done', summary: 'WhatsApp' }); emit({ type: 'followup', call_id: P, channel: 'whatsapp', ts: now(), text: 'Refund of ₹4,000 for order #3982 approved. It reaches your UPI account in 3–5 working days. Your next 2 boxes are skipped; mango flavour added. – NutriPunch' }) }],
          [500, () => tool(P, { id: 'pt8', turn_id: 'p10', tool: 'create_ticket', mode: 'auto', status: 'done', summary: 'ticket closed · tags: damaged, refund, saved' })],
        ])
        endLater(P, 15_000, 'resolved', 164, 0.019)
      }
      return ok
    }
    case 'hello':
      return ok
    case 'whisper_audio':
    case 'agent_audio':
    case 'say':
      return no('Sample calls have no audio. Start the backend for a live call.')
    case 'end_call':
      if (!calls[m.call_id]) return no('call not found')
      endLater(m.call_id, 0, 'resolved', Math.round((now() - calls[m.call_id].started_at) / 1000), 0.01)
      return ok
  }
}

/** Same contract as the socket: snapshot, replay, then live events. Starts the script on first use. */
export function subscribeMockConsole(l: Listener): () => void {
  if (!started) start()
  l({ type: 'snapshot', calls: [], recent: [], approvals: [] })
  for (const m of log) l(m)
  listeners.add(l)
  return () => { listeners.delete(l) }
}

export async function sendMockConsole(m: ConsoleClientMsg): Promise<Ack> {
  await new Promise((r) => setTimeout(r, 250))
  return handle(m)
}
