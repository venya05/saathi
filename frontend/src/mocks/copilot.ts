// Sample Copilot call (Call 2 in docs/DEMO_SCRIPT.md). Used only when USE_MOCKS is on and no live call needs a human.
import { useCallback, useState } from 'react'
import type { Ack, CallView, Item } from '../lib/console'
import type { ConsoleClientMsg } from '../lib/ws'

const T0 = Date.now() - 95_000
const CALL_ID = 'mock_priya'

function initial(): CallView {
  const items: Record<string, Item> = {}
  let seq = 0
  const turn = (id: string, role: 'customer' | 'agent', text: string, text_en: string) => {
    items[id] = { kind: 'turn', seq: ++seq, turn_id: id, role, text, text_en, lang: 'tamil-english', ts: T0 + seq * 8000 }
  }
  const tool = (id: string, t: Partial<Extract<Item, { kind: 'tool' }>>) => {
    items[id] = { kind: 'tool', seq: ++seq, call_id: CALL_ID, id, turn_id: 't3', tool: '', args: {}, mode: 'auto', status: 'done', ts: T0 + seq * 8000, ...t }
  }
  turn('t1', 'customer', 'Subscription cancel pannunga, too much stock irukku.', 'Please cancel my subscription, I have too much stock.')
  turn('t2', 'agent', 'Cancel panna vendam, 2 months skip pannalaama? Stock mudinjathum automatic-aa resume aagum.', 'Instead of cancelling, shall I skip 2 months? It resumes automatically after.')
  turn('t3', 'customer', 'Okay, skip pannunga. Also, last box damaged-aa vandhuchu, ₹4,000 refund venum.', 'Okay, skip it. Also my last box arrived damaged, I want a ₹4,000 refund.')
  tool('tc1', { tool: 'skip_subscription', mode: 'auto', status: 'done', summary: 'skipped 2 months', value_inr: 1798 })
  tool('tc2', { tool: 'verify_otp', mode: 'auto', status: 'done', summary: 'passed' })
  tool('tc3', { tool: 'refund_order', args: { order_id: '3982', amount_inr: 4000 }, mode: 'copilot', status: 'handed_off', summary: 'refund ₹4,000 above ₹1,500 + damaged item' })
  return {
    summary: {
      call_id: CALL_ID, customer_id: 'c02', name: 'Priya Iyer', phone_masked: '+91 94XXX XX031', lang: 'tamil-english',
      reason: 'Refund ₹4,000', state: 'copilot', pending_approvals: 0, otp_verified: true, mood: 'negative', dispute_risk: 'medium',
      started_at: T0, median_latency_ms: 690,
      customer: { ltv_inr: 18400, channel: 'whatsapp', subscriptions: ['Protein subscription ₹899/month'] },
      copilot: { phase: 'active', trigger: 'refund_above_limit', reason: 'Refund ₹4,000 above ₹1,500 + damaged item', by: 'Asha', since: T0 + 60_000 },
    },
    items, memory: ['Prefers Tamil-English', 'Subscribed since March'],
    signals: { mood: 'negative', dispute_risk: 'medium', dispute_words: [] },
    brief: {
      type: 'copilot_brief', call_id: CALL_ID, phase: 'active', trigger: 'refund_above_limit',
      summary: 'Wanted to cancel; accepted a 2-month skip instead.\nLast box (order #3982) arrived damaged; asks for ₹4,000.\nMood: upset but polite · Dispute risk: medium',
      suggested_reply: "I'm sorry about the damaged box, Priya. I'm approving a full refund of ₹4,000 to your original payment method now.",
      suggested_policy: 'POL-REF-02',
      prepared_action: { tool: 'refund_order', args: { order_id: '3982', amount_inr: 4000, method: 'original UPI payment' }, label: 'Refund ₹4,000 · Order #3982' },
    },
  }
}

/** Local stand-in for /ws/console with the same send() contract. */
export function useMockCopilot() {
  const [call, setCall] = useState<CallView>(initial)
  const send = useCallback(async (m: ConsoleClientMsg): Promise<Ack> => {
    await new Promise((r) => setTimeout(r, 300))
    if (m.type === 'run_prepared') {
      setCall((c) => ({ ...c, brief: c.brief && { ...c.brief, prepared_action: null }, items: { ...c.items, tc4: { kind: 'tool', seq: 50, call_id: CALL_ID, id: 'tc4', turn_id: 't3', tool: 'refund_order',
        args: { order_id: '3982', amount_inr: 4000 }, mode: 'copilot', status: 'done', summary: 'refunded ₹4,000 by supervisor', policy_id: 'POL-REF-02', ts: Date.now() } } }))
    } else if (m.type === 'hand_back') {
      setCall((c) => ({ ...c, summary: { ...c.summary, state: 'autopilot', mood: 'positive', copilot: c.summary.copilot && { ...c.summary.copilot, phase: 'handed_back' } } }))
      setTimeout(() => setCall((c) => ({ ...c, items: { ...c.items,
        t4: { kind: 'turn', seq: 60, turn_id: 't4', role: 'agent', lang: 'tamil-english', latency_ms: 640, ts: Date.now(),
          text: 'Priya, unga ₹4,000 refund approve aayiduchu. Confirmation message anuppirukken.',
          text_en: 'Priya, your ₹4,000 refund is approved. I have sent you a confirmation message.' },
        f1: { kind: 'followup', seq: 61, channel: 'whatsapp', ts: Date.now(), text: 'Refund of ₹4,000 for order #3982 approved. It reaches your UPI account in 3–5 working days. – DesiFuel' },
      } })), 900)
    } else if (m.type === 'take_over') {
      setCall((c) => ({ ...c, summary: { ...c.summary, state: 'copilot', copilot: c.summary.copilot && { ...c.summary.copilot, phase: 'active' } } }))
    }
    return { ok: true }
  }, [])
  return { call, send }
}
