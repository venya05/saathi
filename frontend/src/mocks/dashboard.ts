// Sample GET /api/dashboard response (numbers from design/mockups/Dashboard.dc.html).
import type { DashboardData } from '../pages/Dashboard'

export const mockDashboard = (): DashboardData => ({
  headline: 'Saathi resolved 7 in 10 calls on its own; people handled the rest.',
  tiles: { resolved_by_ai_pct: 71, calls: 128, median_latency_ms: 640, approvals: 9, handoffs: 14, revenue_saved_inr: 38400, cost_per_call_usd: 0.14 },
  reasons: [
    { reason: 'where_is_my_order', label: 'Where is my order', count: 44 },
    { reason: 'subscription', label: 'Subscription skip or cancel', count: 23 },
    { reason: 'return', label: 'Return or exchange', count: 19 },
    { reason: 'address_change', label: 'Address change', count: 15 },
    { reason: 'refund', label: 'Refund', count: 14 },
    { reason: 'other', label: 'Other', count: 13 },
  ],
  languages: [
    { lang: 'hinglish', label: 'Hinglish', count: 59 },
    { lang: 'hindi', label: 'Hindi', count: 27 },
    { lang: 'tamil-english', label: 'Tamil-English', count: 18 },
    { lang: 'english', label: 'English', count: 15 },
    { lang: 'other', label: 'Other', count: 9 },
  ],
  retention: { requests: 22, saved: 9, cancelled: 13, top_reason: 'Too much product' },
  recent: [
    { call_id: 'm1', name: 'Priya Iyer', lang: 'tamil-english', reason: 'Cancel + damaged item', handled_by: 'copilot_ai', outcome: 'Saved ₹1,798 · refunded', duration_s: 164, date: '2026-12-02' },
    { call_id: 'm2', name: 'Ramesh Kumar', lang: 'hinglish', reason: 'Address change', handled_by: 'ai_approval', outcome: 'resolved', duration_s: 96, date: '2026-12-02' },
    { call_id: 'm3', name: 'Arjun Mehta', lang: 'hindi', reason: 'Subscription question', handled_by: 'ai', outcome: 'resolved', duration_s: 71, date: '2026-12-02' },
    { call_id: 'm4', name: 'Kavya Reddy', lang: 'english', reason: 'New COD order', handled_by: 'ai', outcome: 'Order placed', duration_s: 122, date: '2026-12-02' },
    { call_id: 'm5', name: 'Imran Shaikh', lang: 'hinglish', reason: 'Chargeback threat', handled_by: 'copilot', outcome: 'escalated', duration_s: 210, date: '2026-12-02' },
  ],
})
