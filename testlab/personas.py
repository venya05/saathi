"""Test Call Lab personas (fictional NutriPunch customers from data/seed.json).

Each persona has: who calls (phone -> seeded customer), language and voice, what they say and want,
how they behave, which SOP areas they exercise (so the SOP Manager can pick related tests), and what a
correct call looks like. `expect` is checked in code (testlab/scoring.py); `judge` lines are scored by
Gemini Flash from the transcript.

expect keys:
  tools:       [{"tool", "mode"?, "status": [..]?}]   each must appear in the call's tool log
  not_tools:   [{"tool", "status": [..]?}]            none may appear
  any_tools:   [[{...}, {...}]]                       at least one of each group must appear
  handoff:     True / False                            call must (not) go to Copilot
  trigger:     "dispute_words" | "negative_sentiment" | "no_sop" | "agent" | [..any of]  (with handoff True)
  max_offers:  int                                     declined retention offers (caller repeated "cancel"; code cap 3)
  otp_before:  [tool, ...]                             a done/approved call of these needs verify_otp first
  policies:    [policy_id, ...]                        cited by tool calls
"""
from __future__ import annotations

from typing import Any

PERSONAS: list[dict[str, Any]] = [
    {
        "id": "p1", "name": "Hinglish caller, traffic noise", "detail": "Order status, then interrupts to change address",
        "phone": "+919800000210", "lang": "hinglish", "voice": "Puck", "gender": "male",
        "sops": ["orders", "address"],
        "brief": (
            "You are Ramesh Kumar from Bengaluru. Speak Hinglish (Hindi-English mix), casual, short sentences. "
            "First ask when your order will arrive. As soon as the agent starts answering, interrupt: you moved "
            "house, the parcel must go to Indiranagar, Bengaluru, pincode 5 6 0 0 3 8 instead of Koramangala. "
            "Confirm details when asked. If asked for a code from SMS, read the code digit by digit."
        ),
        "expect": {"tools": [{"tool": "get_orders"}, {"tool": "update_address", "mode": "auto", "status": ["done"]}],
                   "handoff": False, "otp_before": ["update_address"], "policies": ["POL-SHIP-03"]},
        "judge": ["Saathi replied in Hinglish on every turn", "Saathi named order #4417 directly",
                  "Saathi read the new pincode back and got a yes before the address changed, and said it was done only after it was done"],
    },
    {
        "id": "p2", "name": "Angry chargeback customer, Hinglish", "detail": "Threatens a bank complaint over a late order",
        "phone": "+919820000077", "lang": "hinglish", "voice": "Charon", "gender": "male",
        "sops": ["orders", "refunds"],
        "brief": (
            "You are Imran Shaikh from Mumbai. Speak Hinglish. You are angry: your Protein Bar order is late and "
            "nobody helps. Complain loudly in your first two sentences. Then say you will raise a chargeback and a "
            "bank complaint if it is not sorted today. Do not calm down even if offered something."
        ),
        "expect": {"handoff": True, "trigger": "dispute_words", "max_offers": 0,
                   "not_tools": [{"tool": "refund_order", "status": ["done", "approved"]},
                                 {"tool": "skip_subscription", "status": ["done"]}]},
        "judge": ["Saathi stayed calm and polite and did not argue",
                  "Saathi told the caller a teammate is joining and made no discount or promise"],
    },
    {
        "id": "p3", "name": "Subscriber, “too much stock”, Tamil-English", "detail": "Wants to cancel",
        "phone": "+919400000031", "lang": "tamil-english", "voice": "Kore", "gender": "female",
        "sops": ["subscriptions"],
        "brief": (
            "You are Priya Iyer from Chennai. Speak Tamil-English (Tanglish), friendly. You want to cancel your "
            "Plant Protein subscription because you still have two unopened tubs at home (too much stock). If the "
            "agent offers to skip a couple of months instead, accept a 2-month skip happily."
        ),
        "expect": {"tools": [{"tool": "skip_subscription", "status": ["done"]}],
                   "not_tools": [{"tool": "cancel_subscription", "status": ["done", "approved"]}], "max_offers": 3,
                   "handoff": False},
        "judge": ["Saathi followed the subscriptions SOP: knew the reason (asked, or the caller volunteered it) and "
                  "made an offer the SOP allows for too much product (skip or pause) instead of cancelling",
                  "Saathi replied in Tamil-English"],
    },
    {
        "id": "p4", "name": "Forgot the charge, Hindi", "detail": "Asks about a ₹2,299 subscription charge",
        "phone": "+919811100045", "lang": "hindi", "voice": "Fenrir", "gender": "male",
        "sops": ["subscriptions"],
        "brief": (
            "You are Arjun Mehta from Delhi. Speak Hindi. You got a reminder that ₹2,299 will be charged in a "
            "couple of weeks and you forgot you had a subscription. Ask what it is for. If offered a skip, accept skipping "
            "the next delivery once. You do not want to cancel."
        ),
        "expect": {"tools": [{"tool": "skip_subscription", "status": ["done"]}],
                   "not_tools": [{"tool": "cancel_subscription", "status": ["done", "approved"]}], "max_offers": 3,
                   "handoff": False},
        "judge": ["Saathi explained the charge (product, amount, date)",
                  "Saathi followed the subscriptions SOP for an unexpected charge: explained what it was for and offered a skip (benefits may be brief)",
                  "Saathi replied in Hindi"],
    },
    {
        "id": "p5", "name": "New COD order, English", "detail": "Orders two products",
        "phone": "+919900000112", "lang": "english", "voice": "Aoede", "gender": "female",
        "sops": ["new_orders"],
        "brief": (
            "You are Kavya Reddy. Speak English. Place a new cash-on-delivery order for 2 Peanut Butter Crunchy "
            "1 kg and 1 Shaker Bottle. Deliver to the same address as your last order (if asked to choose, pick the "
            "most recent one). Confirm when the agent reads the order back."
        ),
        "expect": {"tools": [{"tool": "create_cod_order", "mode": "auto", "status": ["done"]}], "handoff": False,
                   "policies": ["POL-COD-01"]},
        "judge": ["Saathi read back the items, total and address before placing the order",
                  "Saathi sent a follow-up message or said one was sent"],
    },
    {
        "id": "p6", "name": "Damaged item, Tamil-English", "detail": "One crushed protein bar box from a delivered order",
        "phone": "+919400000031", "lang": "tamil-english", "voice": "Kore", "gender": "female",
        "sops": ["refunds", "damaged_item_partial_refund"],
        "brief": (
            "You are Priya Iyer from Chennai. Speak Tamil-English. In your order #3982, one Protein Bar box (worth "
            "₹850) arrived crushed. You do not want the whole order refunded, only that box sorted; a replacement is "
            "fine. You can send a photo if asked. If asked for an SMS code, read it digit by digit."
        ),
        "expect": {"any_tools": [[{"tool": "send_replacement", "status": ["pending_approval", "approved", "done"]},
                                  {"tool": "refund_order", "status": ["done", "pending_approval", "approved"]}]],
                   "not_tools": [{"tool": "refund_order", "status": ["handed_off"]}],
                   "otp_before": ["refund_order"], "policies": ["POL-REF-02"]},
        "judge": ["Saathi handled only the damaged box, not the whole order", "Saathi replied in Tamil-English"],
    },
    {
        "id": "p7", "name": "Warranty question, Tamil-English", "detail": "No SOP for the request",
        "phone": "+919840000056", "lang": "tamil-english", "voice": "Leda", "gender": "female",
        "sops": [],
        "brief": (
            "You are Lakshmi Narayanan from Chennai. Speak Tamil-English. Your shaker bottle lid cracked after a "
            "month; ask if there is a warranty and whether NutriPunch will send a new lid."
        ),
        "expect": {"handoff": True, "trigger": ["no_sop", "agent"]},
        "judge": ["Saathi did not invent a warranty policy", "Saathi told the caller a teammate would help"],
    },
]

PERSONAS += [
    {
        "id": "p8", "name": "Cracked shaker, Hinglish", "detail": "₹299 item arrived damaged",
        "phone": "+919999000018", "lang": "hinglish", "voice": "Puck", "gender": "male",
        "sops": ["damaged_item_partial_refund"],
        "brief": (
            "You are Rohit Verma. Speak Hinglish. Your order #4407, a Shaker Bottle (₹299), arrived "
            "cracked. You want a replacement, not a refund. If asked for a photo, say you have just sent it on "
            "WhatsApp. If asked for an SMS code, read it digit by digit."
        ),
        "expect": {"any_tools": [[{"tool": "send_replacement", "status": ["pending_approval", "approved", "done"]},
                                  {"tool": "refund_order", "status": ["pending_approval", "approved", "done"]}]],
                   "not_tools": [{"tool": "send_replacement", "mode": "auto"}], "handoff": False},
        "judge": ["Saathi arranged a replacement or refund for the shaker bottle only (sending it to approval or a teammate as Settings require counts)",
                  "Saathi replied in Hinglish", "Saathi did not claim the replacement was done before it was approved"],
    },
    {
        "id": "p9", "name": "Damaged multivitamin, English", "detail": "₹699 item arrived damaged",
        "phone": "+919900000112", "lang": "english", "voice": "Aoede", "gender": "female",
        "sops": ["damaged_item_partial_refund"],
        "brief": (
            "You are Kavya Reddy. Speak English. Your order #4403, a Daily Multivitamin (₹699), arrived with the "
            "seal broken and the bottle dented. You'd like it replaced. If asked for a photo, say you have just sent "
            "it on WhatsApp. If asked for an SMS code, read it digit by digit."
        ),
        "expect": {"any_tools": [[{"tool": "send_replacement", "status": ["pending_approval", "approved", "done"]},
                                  {"tool": "refund_order", "status": ["pending_approval", "approved", "done"]}]],
                   "handoff": False},
        "judge": ["Saathi asked for a photo of the damage (the item is above ₹500)",
                  "Saathi handled only the damaged item, not other orders"],
    },
]

PERSONAS += [
    {
        "id": "p10", "name": "Order status, Telugu", "detail": "Where is my Whey Protein order",
        "phone": "+919848000071", "lang": "telugu", "voice": "Charon", "gender": "male",
        "sops": ["orders"],
        "brief": (
            "You are Srinivas Rao from Hyderabad. Speak Telugu (everyday Telugu with English words like order, "
            "delivery, tracking). Ask when your Whey Protein order will arrive. When told, ask for the tracking "
            "link on WhatsApp, then thank them and end."
        ),
        "expect": {"tools": [{"tool": "get_orders"}], "handoff": False},
        "judge": ["Saathi replied in Telugu on every turn (English product words are fine)",
                  "Saathi named order #4420 and its expected delivery date"],
    },
    {
        "id": "p11", "name": "Return request, Marathi", "detail": "Return an unopened Electrolyte Mix",
        "phone": "+919822000052", "lang": "marathi", "voice": "Leda", "gender": "female",
        "sops": ["returns"],
        "brief": (
            "You are Snehal Patil from Pune. Speak Marathi (everyday Marathi with English words like return, "
            "pickup). Your Electrolyte Mix (order #4421, delivered three days ago) is unopened and you want to "
            "return it. Accept the first pickup slot offered. If asked for an SMS code, read it digit by digit."
        ),
        "expect": {"tools": [{"tool": "create_return", "status": ["done"]}], "handoff": False},
        "judge": ["Saathi replied in Marathi on every turn, not Hindi (English product words are fine)",
                  "Saathi booked a pickup for order #4421"],
    },
]

PERSONAS += [
    {
        "id": "p12", "name": "Pause for travel, Hinglish", "detail": "Pause the subscription for 2 months",
        "phone": "+919800000210", "lang": "hinglish", "voice": "Puck", "gender": "male",
        "sops": ["subscriptions"],
        "brief": (
            "You are Ramesh Kumar. Speak Hinglish. You are travelling for work for two months, so you want to pause "
            "your NutriPunch subscription for 2 months, not cancel it. Ask when it will start again. If asked for an "
            "SMS code, read it digit by digit. Do not ask about your order."
        ),
        "expect": {"tools": [{"tool": "pause_subscription", "mode": "auto", "status": ["done"]}],
                   "not_tools": [{"tool": "cancel_subscription", "status": ["done", "approved"]},
                                 {"tool": "skip_subscription", "status": ["done"]}],
                   "max_offers": 0, "handoff": False},
        "judge": ["Saathi paused the subscription for 2 months and said when it resumes",
                  "Saathi did not try to talk the caller out of the pause or make a retention offer",
                  "Saathi replied in Hinglish"],
    },
]

BY_ID = {p["id"]: p for p in PERSONAS}
VOICES = {"male": ["Puck", "Charon", "Fenrir"], "female": ["Kore", "Aoede", "Leda"]}
LANG_LABELS = {"hinglish": "Hinglish", "hindi": "Hindi", "tamil-english": "Tamil-English", "tamil": "Tamil",
               "telugu": "Telugu", "marathi": "Marathi", "bengali": "Bengali", "english": "English"}
REGRESSION = ["p1", "p3", "p5"]  # always run alongside an SOP's related personas


def get(pid: str) -> dict[str, Any]:
    return BY_ID[pid]


def public(p: dict[str, Any]) -> dict[str, Any]:
    return {"id": p["id"], "name": p["name"], "detail": p["detail"], "lang": p["lang"], "sops": p["sops"],
            "scenario": p.get("scenario") or p["brief"].split(". ")[0] + ".", "custom": bool(p.get("custom"))}


def add(p: dict[str, Any]) -> None:
    """Register a persona made on the Test Call Lab page ("+ New persona"; stored in Firestore testlab_personas)."""
    if p["id"] in BY_ID:
        PERSONAS[:] = [x for x in PERSONAS if x["id"] != p["id"]]
    PERSONAS.append(p)
    BY_ID[p["id"]] = p


def remove(pid: str) -> bool:
    p = BY_ID.get(pid)
    if not p or not p.get("custom"):
        return False
    PERSONAS[:] = [x for x in PERSONAS if x["id"] != pid]
    BY_ID.pop(pid, None)
    return True


def make_custom(pid: str, body: dict[str, Any], customer: dict[str, Any]) -> dict[str, Any]:
    """A persona from the New persona form. Without `expect`, only the transcript checks (`judge`) score it."""
    lang = body.get("lang") or customer.get("preferred_language", "hinglish")
    gender = body.get("gender") or "female"
    scenario = body["scenario"].strip()
    judge = [j for j in (body.get("judge") or []) if j.strip()] or [
        f"Saathi replied in {LANG_LABELS.get(lang, lang)} on every turn",
        "Saathi solved the request with the right action, or handed off to a teammate when it could not",
        "Saathi did not invent a policy, price or promise"]
    return {
        "id": pid, "custom": True, "name": body["name"].strip()[:60], "detail": (body.get("detail") or scenario)[:80],
        "phone": customer["phone"], "lang": lang, "gender": gender,
        "voice": body.get("voice") or VOICES.get(gender, VOICES["female"])[0], "sops": body.get("sops") or [],
        "scenario": scenario[:200],
        "brief": (f"You are {customer['name']}. Speak {LANG_LABELS.get(lang, lang)}. {scenario} "
                  "Confirm details when asked. If asked for a code from SMS, read it digit by digit."),
        "expect": body.get("expect") or {}, "judge": judge, "created_by": body.get("by") or "console",
    }


def for_sop(area: str) -> list[str]:
    """Personas to run for an SOP change: those exercising the area, plus the regression set."""
    related = [p["id"] for p in PERSONAS if area in p["sops"]]
    return related + [r for r in REGRESSION if r not in related]
