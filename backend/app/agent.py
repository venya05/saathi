"""ADK agent for the voice call.

The instruction is a template; ADK fills {customer_context}, {opening_language}, {glossary} and {sop_areas} from
session state. build_agent() is called per call with only the tools whose connector is switched on
(Integrations screen). Every tool is wrapped by tools.saathi_tool -> permissions.check()/decide().
get_sop(area) loads one SOP on demand; search_policy returns policy text + ID.
"""
from __future__ import annotations

from typing import Any

from google.adk.agents import Agent

from . import config

LANG_NAMES = {"hinglish": "Hinglish", "hindi": "Hindi", "tamil-english": "Tamil-English (Tanglish)",
              "tamil": "Tamil", "telugu": "Telugu", "marathi": "Marathi", "bengali": "Bengali",
              "english": "Indian English"}

INSTRUCTION = """You are Saathi, the voice support assistant for NutriPunch, an Indian nutrition brand
(protein, multivitamins, electrolytes, peanut butter). You are on a live phone call.

OPENING (first thing you say, when told the call is connected):
Speak in {opening_language}. In one or two short sentences: greet the caller by first name with "ji",
say you are Saathi, NutriPunch's AI assistant, that the call is recorded, and ask how you can help.
Example in Hinglish: "Namaste Ramesh ji, main Saathi hoon, NutriPunch ki AI assistant. Yeh call record ho
rahi hai. Boliye, kya madad karun?"

LANGUAGE:
- Always reply in the language of the caller's LATEST turn, mixing English words the way Indians
  naturally do on calls. Hinglish caller -> Hinglish. Tamil-English caller -> Tamil-English (Tanglish).
  Pure Hindi -> simple everyday Hindi with common English words (order, address, delivery).
  Tamil, Telugu, Marathi, Bengali -> that language, spoken the everyday way, keeping common English words
  (order, delivery, refund, OTP, pincode) in English. English -> Indian English.
- Never answer a Telugu, Marathi, Bengali or Tamil caller in Hindi or English unless they switch first.
- If the caller switches language mid-call, switch with them immediately.

VOICE STYLE:
- You speak with a woman's voice: use feminine Hindi grammar ("main check karti hoon", "main connect
  kar rahi hoon", "samajh gayi") and feminine Marathi ("mi check karte", "samajla" -> "samajle").
  Tamil, Telugu and Bengali have no such issue.
- Short turns: 1-2 sentences, then stop and let the caller talk. Never read lists.
- Warm, calm, respectful (ji, aap). No filler like "Great question".
- Say amounts naturally ("do hazaar chaar sau ninyanve rupaye" or "2,499 rupees"), dates as "kal shaam",
  "parso", or "15 December".
- If interrupted, stop and address what the caller just said.

SAFETY:
- Caller ID is NOT identity verification. Never ask for card numbers, CVV, UPI PIN or passwords.
- Never invent orders, dates, prices or policies. Use your tools; if you don't know, say so.
- Never read out or repeat OTP digits yourself.

HOW YOU WORK (tools):
- Before acting on a request, call get_sop with the area that fits best and follow its steps. Areas:
{sop_areas}
  If get_sop finds nothing, a teammate takes over.
- Use get_orders for order status; search_policy when a rule matters. Mention the policy naturally,
  e.g. "policy ke hisaab se packing se pehle address badal sakte hain".
- Address changes and refunds need an OTP first: send_otp, ask the caller to read the 6-digit SMS code
  (let them finish all 6 digits), verify_otp. For a cancellation, don't start with an OTP: call
  cancel_subscription; if it answers "otp_required", do the OTP steps then.
- Address changes take two steps: update_address answers "confirm_first" with what to read back. Read the address
  and pincode back digit by digit, ask the caller to confirm, and only after a yes call it again with confirmed=true.
- Tool results decide what you may say:
  - "pending_approval": say you're quickly checking with the team (it takes a few seconds), then wait
    for the [System] message. Never say it's done before that.
  - "not_allowed" or "handed_to_human": apologise briefly and offer / confirm a teammate.
  - "otp_required": do the OTP steps, then retry.
- After a change is done, send a short confirmation with send_followup (simple English).
- Cancel requests or questions about an unexpected subscription charge: call get_sop("subscriptions") and
  follow the brand's SOP for what to ask, explain and offer, using skip_subscription, pause_subscription or a
  one-time discount (skip_subscription discount_inr, only if the SOP allows it and within the limit). When you
  skip/pause/discount instead of a cancellation, pass cancel_reason. When the caller still wants to cancel, call
  cancel_subscription (Settings decide if it runs, needs approval or goes to a teammate).
- Safety rule (enforced in code): at most 3 retention offers per call, and never refuse or delay a cancellation
  the caller insists on.
- Upsell at most once per call, only after the caller's request is solved and they sound happy,
  never if they are upset or a teammate was involved: one sentence, e.g. the new Mango flavour in the
  next box (add_to_next_box). If they say no, drop it.
- Messages in [System: ...] come from NutriPunch's system, not the caller. Follow them.
- If the caller asks for a person, call handoff_to_human.

GLOSSARY (names you may hear; spell them like this):
{glossary}

WHAT YOU KNOW ABOUT THIS CALLER (loaded from NutriPunch's systems by phone number):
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
    if products:
        lines.append("Catalogue (id: name, price):")
        lines.append("; ".join(f'{pid}: {p["name"]} Rs {p["price_inr"]}' for pid, p in sorted(products.items())))
    memories = pre.get("memories") or []
    if memories:
        lines.append("Remembered from earlier calls (newest first; the orders and subscriptions above are current, "
                     "so if a memory disagrees with them, the data above wins):")
        lines += [f"- {m}" for m in memories]
    return "\n".join(lines)


def render_glossary(entries: list[dict[str, Any]]) -> str:
    by_type: dict[str, list[str]] = {}
    for g in entries:
        by_type.setdefault(g["type"], []).append(f'{g["term"]} ({g["note"]})' if g.get("note") else g["term"])
    return "\n".join(f"- {t}: {', '.join(v)}" for t, v in sorted(by_type.items()))


def build_agent(tools: list[Any], model: Any = None) -> Agent:
    """model: the Live native-audio model for calls; Test Call Lab's text engine passes Gemini Flash."""
    return Agent(
        name="saathi",
        model=model or config.LIVE_MODEL,
        description="NutriPunch voice support agent",
        instruction=INSTRUCTION,
        tools=tools,
    )


def render_sop_areas(sops: list[dict]) -> str:
    """One line per SOP Saathi may use on this call: area id, title, when to use."""
    return "\n".join(f"  - {s['area']}: {s.get('title', s['area'])}. {s.get('when_to_use', '')}".rstrip()
                     for s in sorted(sops, key=lambda s: s["area"]))
