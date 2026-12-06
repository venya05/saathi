// Per-call money: Gemini cost in ₹, resolved yes/no, revenue saved and upsell (shown apart, upsell is a bonus).

/** ₹ per $1 when the server sends only USD: the rate Google applied to this project's credit (₹9,523 = $100). */
export const INR_PER_USD = 95.23

/** Cost of one call in ₹: the server's ₹ figure if it sends one, else its USD cost at INR_PER_USD. */
export function costInr(c: { cost_inr?: number | null; cost_usd?: number | null }): number | null {
  if (c.cost_inr != null) return c.cost_inr
  if (c.cost_usd != null) return c.cost_usd * INR_PER_USD
  return null
}

/** ₹0.72 for paise-level call costs, ₹1,798 for whole rupees. */
export function fmtInr(n: number): string {
  if (Math.abs(n) < 100 && !Number.isInteger(n)) return '₹' + n.toFixed(2)
  return '₹' + Math.round(n).toLocaleString('en-IN')
}

/** Outcomes that mean the caller's request was done (by Saathi or a person); the rest are not. */
export function isResolved(outcome: string | null | undefined): boolean | null {
  if (!outcome) return null
  const o = outcome.toLowerCase()
  if (/^(resolved|order_placed|saved|cancelled)$/.test(o) || o.startsWith('saved ')) return true
  if (/^(handed_off|escalated|abandoned|no_action)$/.test(o)) return false
  return null
}

/** Call outcome in words (Console cards, ended-call totals). no_action (6 Dec) = nothing was handled: neutral. */
export function outcomeLabel(outcome: string | null | undefined): string {
  const o = (outcome ?? '').toLowerCase()
  return o === 'resolved' ? 'resolved' : o === 'handed_off' ? 'handed off' : o === 'abandoned' ? 'caller hung up' : o === 'no_action' ? 'no action' : (outcome ?? '')
}

/** "Saved ₹1,798" -> 1798 (the dashboard's outcome text for a retention save). */
export function savedFromOutcome(outcome: string | null | undefined): number | null {
  const m = outcome?.match(/saved\s*₹\s*([\d,]+)/i)
  return m ? Number(m[1].replace(/,/g, '')) : null
}

type Chip = { tool: string; status: string; value_inr?: number | null }
const DONE = new Set(['done', 'approved'])

/** From a call's tool calls: retention saves (skip/pause/discount instead of cancel) and upsells. */
export function callValue(tools: Chip[]): { saved: number; upsell: number } {
  let saved = 0, upsell = 0
  for (const t of tools) {
    if (!DONE.has(t.status) || !t.value_inr) continue
    if (t.tool === 'skip_subscription' || t.tool === 'pause_subscription') saved += t.value_inr
    else if (t.tool === 'add_to_next_box') upsell += t.value_inr
  }
  return { saved, upsell }
}
