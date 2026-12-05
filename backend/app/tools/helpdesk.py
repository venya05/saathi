"""Tickets (built in): tickets are created inside Saathi (connector id "helpdesk", connected by default) + handoff:
create_ticket, handoff_to_human."""
from __future__ import annotations

from typing import Any

from google.adk.tools import ToolContext

from .. import store
from . import Plan, call_of, saathi_tool


@saathi_tool("create_ticket")
async def create_ticket(tool_context: ToolContext, subject: str, summary: str, tags: list[str]) -> Plan:
    """Create a Saathi ticket for follow-up work after the call.

    Args:
        subject: One line, e.g. "Damaged box photo pending".
        summary: Two or three sentences in English.
        tags: Short tags, e.g. ["damaged", "refund"].
    """
    call = call_of(tool_context)

    async def execute() -> dict[str, Any]:
        tid = "DRYRUN" if call.dry_run else await store.add_doc("tickets", {
            "call_id": call.call_id, "customer_id": call.customer_id, "subject": subject, "summary": summary, "tags": tags})
        return {"status": "created", "ticket_id": tid, "summary": f"Ticket: {subject}"}

    return Plan(execute=execute, summary=f"Ticket: {subject}")


@saathi_tool("handoff_to_human")
async def handoff_to_human(tool_context: ToolContext, reason: str) -> Plan:
    """Bring a NutriPunch teammate onto the call (Copilot). Use when the caller asks for a person, when
    a tool says you are not allowed, when there is no SOP, or when the caller is upset or mentions a
    dispute (chargeback, bank complaint, consumer court/forum).

    Args:
        reason: Short English reason, e.g. "caller asked for a person".
    """
    call = call_of(tool_context)

    async def execute() -> dict[str, Any]:
        await call.handoff(reason=reason, trigger="agent")
        return {"status": "teammate_joining",
                "instruction": "Tell the caller, in their language, that a teammate is joining now and to stay on the line.",
                "summary": f"Handoff: {reason}"}

    return Plan(execute=execute, summary=f"Handoff: {reason}")
