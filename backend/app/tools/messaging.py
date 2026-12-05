"""Messaging connector + OTP: send_otp, verify_otp, send_followup.
OTP delivery is mocked: the code appears as an SMS card on the customer page only; consoles see "••••13".
It is never returned to the model, and 6-digit runs are masked in every transcript."""
from __future__ import annotations

import hashlib
import secrets
import time
from typing import Any

from google.adk.tools import ToolContext

from .. import store
from ..hub import hub
from ..privacy import mask_phone
from . import Plan, call_of, saathi_tool
from ._common import digits

OTP_TTL_S = 300
OTP_MAX_ATTEMPTS = 3


@saathi_tool("send_otp")
async def send_otp(tool_context: ToolContext) -> Plan:
    """Send a 6-digit one-time code by SMS to the caller's registered number. Required before
    refunds, cancellations and address changes. Then ask the caller to read the code out."""
    call = call_of(tool_context)
    phone = call.pre["customer"]["phone"]

    async def execute() -> dict[str, Any]:
        code = f"{secrets.randbelow(10**6):06d}"
        call.otp = {"hash": hashlib.sha256(code.encode()).hexdigest(), "expires": time.time() + OTP_TTL_S, "attempts": 0}
        call.otp_verified = False
        call.otp_codes.append(code)
        # Consoles get only the last 2 digits; the full code goes to this call's customer socket (the mock SMS).
        hub.publish({"type": "otp_sent", "call_id": call.call_id, "code_masked": "••••" + code[-2:], "channel": "sms",
                     "expires_s": OTP_TTL_S})
        await call._send({"type": "otp_sent", "code": code, "channel": "sms", "expires_s": OTP_TTL_S})
        await call.push_followup(f"NutriPunch verification code: {code}. Valid for 5 minutes.", channel="sms")
        if not call.dry_run:
            await store.set_doc("otps", call.call_id, {"hash": call.otp["hash"], "expires": call.otp["expires"]})
        return {"status": "sent", "to": mask_phone(phone),
                "instruction": "Ask the caller to read out the 6-digit code from the SMS. Let them finish all 6 digits "
                               "(they may pause between digits), then call verify_otp.",
                "summary": f"OTP sent to {mask_phone(phone)}"}

    return Plan(execute=execute, summary=f"OTP to {mask_phone(phone)}")


@saathi_tool("verify_otp")
async def verify_otp(tool_context: ToolContext, code: str) -> Plan:
    """Check the 6-digit code the caller read out.

    Args:
        code: The digits the caller said, e.g. "482913".
    """
    call = call_of(tool_context)
    otp = call.otp

    async def execute() -> dict[str, Any]:
        if not otp:
            return {"status": "no_code_sent", "instruction": "Call send_otp first.", "summary": "No OTP sent"}
        if time.time() > otp["expires"]:
            return {"status": "expired", "instruction": "Send a new code with send_otp.", "summary": "OTP expired"}
        if otp["attempts"] >= OTP_MAX_ATTEMPTS:
            return {"status": "locked", "instruction": "Too many wrong codes. Offer a teammate.", "summary": "OTP locked"}
        if len(digits(code)) != 6:  # heard only part of it (a pause between digits): don't burn an attempt
            return {"status": "incomplete", "heard_digits": len(digits(code)),
                    "instruction": "You heard fewer than 6 digits. Ask the caller for the full 6-digit code again.",
                    "summary": "OTP incomplete"}
        otp["attempts"] += 1
        ok = hashlib.sha256(digits(code).encode()).hexdigest() == otp["hash"]
        call.otp_verified = ok
        hub.publish({"type": "otp_status", "call_id": call.call_id, "verified": ok})
        call.publish_summary()
        if ok:
            return {"status": "verified", "summary": "OTP verified"}
        left = OTP_MAX_ATTEMPTS - otp["attempts"]
        return {"status": "wrong_code", "attempts_left": left,
                "instruction": "Ask them to read the code again, slowly." if left else "Offer a teammate.",
                "summary": f"Wrong OTP ({left} left)"}

    return Plan(execute=execute, summary="Verify OTP")


@saathi_tool("send_followup")
async def send_followup(tool_context: ToolContext, text: str) -> Plan:
    """Send a short follow-up message on the caller's own channel (WhatsApp, SMS or email),
    e.g. a confirmation after a change. Write it in simple English, under 200 characters.

    Args:
        text: The message, e.g. "Address updated for order #4417: Indiranagar, Bengaluru 560038. Delivery tomorrow evening."
    """
    call = call_of(tool_context)
    channel = call.pre["customer"]["channel"]

    async def execute() -> dict[str, Any]:
        await call.push_followup(text.strip()[:300])
        return {"status": "sent", "channel": channel, "summary": f"Follow-up on {channel}"}

    return Plan(execute=execute, summary=f"Follow-up on {channel}")
