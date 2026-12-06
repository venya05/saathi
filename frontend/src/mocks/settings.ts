import type { Mode } from '../lib/ws'

// Sample /api/settings + /api/integrations (from data/seed.json). Used only when mocks are on and the backend is down.
export const mockSettings = () => ({
  tools: ([
  {
    "key": "get_orders",
    "label": "Track an order",
    "tool": "get_orders",
    "mode": "auto"
  },
  {
    "key": "search_policy",
    "label": "Answer from your policies",
    "tool": "search_policy",
    "mode": "auto"
  },
  {
    "key": "update_address",
    "label": "Change delivery address",
    "tool": "update_address",
    "mode": "auto"
  },
  {
    "key": "create_return",
    "label": "Start a return or exchange",
    "tool": "create_return",
    "mode": "auto"
  },
  {
    "key": "skip_subscription",
    "label": "Skip a month or change frequency",
    "tool": "skip_subscription",
    "mode": "auto"
  },
  {
    "key": "pause_subscription",
    "label": "Pause a subscription (1–3 months)",
    "tool": "pause_subscription",
    "mode": "auto"
  },
  {
    "key": "cancel_subscription",
    "label": "Cancel a subscription",
    "tool": "cancel_subscription",
    "mode": "copilot"
  },
  {
    "key": "add_to_next_box",
    "label": "Add an item to the next box (upsell)",
    "tool": "add_to_next_box",
    "mode": "auto"
  },
  {
    "key": "refund_small",
    "label": "Refund up to the limit",
    "tool": "refund_order",
    "mode": "auto"
  },
  {
    "key": "refund_large",
    "label": "Refund above the limit",
    "tool": "refund_order",
    "mode": "approval"
  },
  {
    "key": "damaged_item",
    "label": "Damaged-item complaint",
    "tool": "refund_order",
    "mode": "copilot"
  },
  {
    "key": "create_cod_order",
    "label": "Place a new COD order",
    "tool": "create_cod_order",
    "mode": "auto"
  },
  {
    "key": "send_payment_link",
    "label": "Send a UPI payment link",
    "tool": "send_payment_link",
    "mode": "auto"
  },
  {
    "key": "send_replacement",
    "label": "Send a replacement for a damaged item",
    "tool": "send_replacement",
    "mode": "approval"
  },
  {
    "key": "change_payment",
    "label": "Change payment details",
    "tool": "change_payment_details",
    "mode": "off"
  }
] as { key: string; label: string; tool: string; mode: Mode }[]),
  limits: {"refund_auto_max_inr": 1000, "retention_discount_max_inr": 200, "cod_max_inr": 5000, "otp_required_for": ["refund_order", "cancel_subscription", "update_address"], "dispute_words": ["chargeback", "bank complaint", "consumer court", "consumer forum", "police complaint"]},
})

export const mockIntegrations = () => [
  {
    "connector": "store",
    "name": "Store + orders",
    "connected": true,
    "tools": [
      "get_orders",
      "update_address",
      "create_cod_order"
    ]
  },
  {
    "connector": "subscriptions",
    "name": "Subscriptions + loyalty",
    "connected": true,
    "tools": [
      "skip_subscription",
      "pause_subscription",
      "cancel_subscription",
      "add_to_next_box"
    ]
  },
  {
    "connector": "payments",
    "name": "Payments",
    "connected": true,
    "tools": [
      "send_payment_link",
      "refund_order"
    ]
  },
  {
    "connector": "shipping",
    "name": "Shipping + returns",
    "connected": true,
    "tools": [
      "create_return",
      "send_replacement"
    ]
  },
  {
    "connector": "messaging",
    "name": "Messaging",
    "connected": true,
    "tools": [
      "send_followup",
      "send_otp"
    ]
  },
  {
    "connector": "helpdesk",
    "name": "Tickets (built in)",
    "description": "Tickets are created inside Saathi",
    "connected": true,
    "tools": [
      "create_ticket"
    ]
  }
]
