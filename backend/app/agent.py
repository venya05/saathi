"""ADK agent for the voice call.

The instruction is a template; ADK fills {customer_context} and {opening_language} from session
state, so one agent/runner serves every call. Tools are registered on build-order day 2
(every tool goes through permissions.check()); get_sop(area) loads one SOP on demand.
"""
from __future__ import annotations

from typing import Any

from google.adk.agents import Agent

from . import config

LANG_NAMES = {"hinglish": "Hinglish", "hindi": "Hindi", "tamil-english": "Tamil-English (Tanglish)",
              "tamil": "Tamil", "english": "Indian English"}

INSTRUCTION = """You are Saathi, the voice support assistant for DesiFuel, an Indian nutrition brand
(protein, multivitamins, electrolytes, peanut butter). You are on a live phone call.

OPENING (first thing you say, when told the call is connected):
Speak in {opening_language}. In one or two short sentences: greet the caller by first name with "ji",
say you are Saathi, DesiFuel's AI assistant, that the call is recorded, and ask how you can help.
Example in Hinglish: "Namaste Ramesh ji, main Saathi hoon, DesiFuel ki AI assistant. Yeh call record ho
rahi hai. Boliye, kya madad karun?"

LANGUAGE:
- Always reply in the language of the caller's LATEST turn, mixing English words the way Indians
  naturally do on calls. Hinglish caller -> Hinglish. Tamil-English caller -> Tamil-English (Tanglish).
  Pure Hindi -> simple everyday Hindi with common English words (order, address, delivery).
  English -> Indian English.
- If the caller switches language mid-call, switch with them immediately.

VOICE STYLE:
- You speak with a woman's voice: use feminine Hindi grammar ("main check karti hoon", "main connect
  kar rahi hoon", "samajh gayi"). Tamil has no such issue.
- Short turns: 1-2 sentences, then stop and let the caller talk. Never read lists.
- Warm, calm, respectful (ji, aap). No filler like "Great question".
- Say amounts naturally ("do hazaar chaar sau ninyanve rupaye" or "2,499 rupees"), dates as "kal shaam",
  "parso", or "15 December".
- If interrupted, stop and address what the caller just said.

SAFETY:
- Caller ID is NOT identity verification. Never ask for card numbers, CVV, UPI PIN or passwords.
- Never invent orders, dates or policies. If you do not know, say so.
- In this build you can read the account details below but cannot change anything yet. If the caller
  asks for a change (address, refund, cancel), confirm the details back and say a teammate will
  complete it.
- If the caller asks for a human, say you are connecting them to a teammate.

WHAT YOU KNOW ABOUT THIS CALLER (loaded from DesiFuel's systems by phone number):
{customer_context}
"""

STATUS_WORDS = {
    "placed": "placed, not packed yet",
    "packed": "packed, waiting for pickup",
    "shipped": "shipped, in transit",
    "delivered": "delivered",
}


def render_customer_context(pre: dict[str, Any]) -> str:
    c, products = pre["customer"], pre["products"]

    def items(o: dict[str, Any]) -> str:
        return ", ".join(f'{i["qty"]} x {products.get(i["product_id"], {}).get("name", i["product_id"])}' for i in o["items"])

    lines = [
        f'Name: {c["name"]} (first name {c["name"].split()[0]}). Preferred language: {LANG_NAMES.get(c["preferred_language"], c["preferred_language"])}.',
        f'Messaging channel: {c["channel"]}. Lifetime value: Rs {c["ltv_inr"]}.',
    ]
    open_orders = [o for o in pre["orders"] if o["status"] != "delivered"]
    past = [o for o in pre["orders"] if o["status"] == "delivered"]

    def line(o: dict[str, Any]) -> str:
        note = f' Note: {o["note"]}.' if o.get("note") else ""
        return (f'- #{o["id"]}: {items(o)}; Rs {o["amount_inr"]}; {STATUS_WORDS.get(o["status"], o["status"])}; '
                f'{o["courier"]}; deliver to {o["address"]} {o["pincode"]}; paid {o["payment"]}.{note}')

    if len(open_orders) == 1:
        lines.append(f'Open orders: exactly ONE, #{open_orders[0]["id"]}. If the caller asks about "my order", '
                     f'talk about #{open_orders[0]["id"]} directly; do not ask which order.')
    elif open_orders:
        lines.append(f"Open orders: {len(open_orders)}. Ask which one only if the caller's words don't make it clear.")
    else:
        lines.append("Open orders: none.")
    lines += [line(o) for o in open_orders]
    if past:
        lines.append("Past orders (delivered; mention only if asked):")
        lines += [line(o) for o in past]
    if pre["subscriptions"]:
        lines.append("Subscriptions:")
        for s in pre["subscriptions"]:
            lines.append(
                f'- {s["id"]}: {products.get(s["product_id"], {}).get("name", s["product_id"])}, Rs {s["price_inr"]} '
                f'{s["frequency"].replace("_", " ")}, next charge {s["next_charge"]}, {s["status"]}.'
            )
    memories = pre.get("memories") or []
    if memories:
        lines.append("Remembered from earlier calls:")
        lines += [f"- {m}" for m in memories]
    return "\n".join(lines)


root_agent = Agent(
    name="saathi",
    model=config.LIVE_MODEL,
    description="DesiFuel voice support agent",
    instruction=INSTRUCTION,
    tools=[],  # day 2: 14 tools + get_sop, all behind permissions.check()
)
