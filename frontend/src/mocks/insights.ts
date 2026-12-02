// Sample Insights agent answers (design/mockups/Insights.dc.html, EnterpriseChat.dc.html).
import type { Answer, DraftSop } from '../pages/Insights'

const HANDOFFS: Answer = {
  answer_md: '**Handoffs rose from 9% to 14% of calls this week.** The main cause is damaged-item refunds above ₹1,500: 6 of the 14 handoffs, all from one courier route into Chennai.',
  bullets: [
    'No SOP covers “damaged item, partial refund”, so Saathi hands these to a person',
    '4 of the 6 callers spoke Tamil-English; average wait for a person was 2 min 10 s',
    'Dispute words appeared in 2 calls; both were resolved in Copilot',
  ],
  sources: ['call log (BigQuery)', 'Refunds SOP (Drive)'],
  draft_topic: 'damaged item partial refund',
}

const ANSWERS: [RegExp, Answer][] = [
  [/handoff|hand-off|escalat/i, HANDOFFS],
  [/cancel|retention|churn|saved/i, {
    answer_md: '**Saathi saved 9 of 22 cancel requests this week (41%), worth ₹38,400.** Most saves came from a 1–2 month skip offered to people with too much product.',
    bullets: ['13 customers cancelled at once when they asked again; no one got a second offer', 'Top reason: too much product (12), then too expensive (6)', 'Discount offers stayed within the ₹200 limit on every call'],
    sources: ['call log (BigQuery)', 'Subscriptions SOP (Drive)'],
  }],
  [/language|tamil|hindi|hinglish/i, {
    answer_md: '**Hinglish is 46% of calls, Hindi 21%, Tamil-English 14%, English 12%.** AI resolution is similar across languages (68–74%).',
    bullets: ['Tamil-English calls grew 3 points, mostly from Chennai', 'Median latency is 640 ms in every language'],
    sources: ['call log (BigQuery)'],
  }],
]

export function mockAsk(question: string): Answer {
  return ANSWERS.find(([re]) => re.test(question))?.[1] ?? {
    answer_md: '**128 calls this week; Saathi resolved 71% on its own.** Ask me about handoffs, cancellations, languages or a specific SOP.',
    bullets: ['Median reply latency 640 ms', 'Gemini cost $0.14 per call'],
    sources: ['call log (BigQuery)'],
  }
}

export function mockDraftSop(_topic: string): DraftSop {
  return {
    area: 'damaged_item_partial_refund', title: 'Damaged item, partial refund', status: 'draft', calls: 6,
    steps: [
      "Apologise and ask for a photo of the damage (sent on the customer's channel)",
      'Verify the caller with an OTP',
      "Offer a replacement first; if declined, refund the damaged items' value",
      'Refunds up to ₹1,500: Auto. Above: Approval',
      'Tag the courier route for the weekly report',
    ],
  }
}

export const SAMPLE_QUESTION = 'Why did handoffs rise this week?'
export const SAMPLE_ANSWER = HANDOFFS
