"""Insights agent (ADK, Gemini Flash): answers a manager's questions over the BigQuery call log and drafts SOPs
from calls a teammate resolved (drafts enter the normal SOP draft flow; never live).

Two surfaces, same tools:
  - console: /api/insights/ask runs build_agent("console"), which returns JSON for the Insights page
  - Gemini Enterprise app "Saathi Insights": root_agent ("chat", markdown), deployed to Agent Runtime
"""
from __future__ import annotations

from typing import Any

from google.adk.agents import Agent
from google.adk.models import Gemini
from google.adk.tools import ToolContext
from google.genai import types

from app import config, sops

from . import core


async def call_stats(tool_context: ToolContext, days: int = 7) -> dict[str, Any]:
    """Call-log numbers for the last `days` days next to the `days` before them: calls, handoffs and handoff %,
    AI resolution %, retention saves/cancels, revenue saved, latency, cost per call, plus breakdowns of
    handoffs by reason, by trigger (no_sop, dispute_words, negative_sentiment, agent) and by language.

    Args:
        days: Length of each period in days (7 = this week vs last week).
    """
    tool_context.state["used_bq"] = True
    return await core.call_stats(days)


async def find_calls(tool_context: ToolContext, words: str = "", handed_off_only: bool = True, days: int = 30) -> dict[str, Any]:
    """Recent calls with their English summaries (what the customer wanted, what was done, who resolved it).
    Use it to explain WHY numbers moved and to find calls a teammate resolved.

    Args:
        words: Keywords to match in summaries, e.g. "damaged refund"; empty = all.
        handed_off_only: Only calls a teammate handled (Copilot).
        days: How far back to look.
    """
    tool_context.state["used_bq"] = True
    return {"calls": await core.find_calls(handed_off_only, words, days)}


async def run_sql(tool_context: ToolContext, sql: str) -> dict[str, Any]:
    """Run one read-only BigQuery SELECT over saathi.calls for anything call_stats doesn't cover. Columns: call_id,
    source, date (DATE, IST), started_at, customer_id, language, reason (where_is_my_order|subscription|return|
    address_change|refund|new_order|other), handled_by (ai|ai+approval|human (copilot)), outcome,
    handoff_trigger, retention_action (saved|cancelled), retention_reason, revenue_saved_inr, upsell_inr,
    median_latency_ms, turns, interruptions, approvals, duration_s, cost_usd, summary_en,
    tool_calls (REPEATED tool, mode, status, policy_id, value_inr).

    Args:
        sql: A single SELECT using the table name saathi.calls.
    """
    tool_context.state["used_bq"] = True
    return await core.run_sql(sql)


async def list_sops(tool_context: ToolContext) -> dict[str, Any]:
    """The SOPs Saathi follows (area, title, live/draft versions), to spot requests no SOP covers."""
    tool_context.state["used_sops"] = True
    return {"sops": await sops.list_rows()}


async def draft_sop(tool_context: ToolContext, topic: str) -> dict[str, Any]:
    """Draft an SOP for a topic from calls a teammate resolved, and save it as a DRAFT (the live SOP and calls are
    untouched; someone tests and publishes it on the SOPs page). Only when the user asks for a draft.

    Args:
        topic: Short topic, e.g. "damaged item partial refund".
    """
    tool_context.state["used_sops"] = True
    via = tool_context.state.get("via", "gemini_enterprise")
    try:
        r = await core.draft_sop(topic, via=via)
    except sops.SopError as e:
        return {"error": e.code, "message": e.message}
    return {k: r[k] for k in ("area", "version", "title", "steps", "calls")} | {
        "blocking_conflicts": [c["message"] for c in r["conflicts"] if c["blocking"]]}


TOOLS = [call_stats, find_calls, run_sql, list_sops, draft_sop]

_BASE = """You are the Insights agent for NutriPunch (an Indian nutrition D2C brand). Managers ask you about Saathi,
the AI voice agent that answers customer calls: resolution, handoffs to humans, languages, retention, revenue
saved, latency, cost. Answer from data only: call call_stats first for any "how / why / did X change" question,
then find_calls to explain the cause from call summaries. Never invent numbers; say when data is thin.
When a cause is a type of request that no live SOP covers (or that keeps going to humans), say so and suggest
drafting an SOP. Draft one (draft_sop) only when asked; drafts are never live until tested and published on the
SOPs page. All data is fictional demo data."""

_CONSOLE = _BASE + """
Reply with JSON only (no markdown fences):
{"answer_md": "<one or two sentences; **bold** the key finding with its numbers>",
 "bullets": ["<2-4 short supporting facts with numbers>"],
 "draft_topic": "<short topic for an SOP that would fix the gap, or empty>"}"""

_CHAT = _BASE + """
Reply in short markdown: the finding in bold first, then 2-4 bullets with numbers. If you suggest an SOP, offer to
draft it. After drafting, give the title, the steps, how many calls it came from, and say it is a draft to test
and publish on the SOPs page."""


def build_agent(mode: str = "chat", model: Any = None) -> Agent:
    model = model or Gemini(model=config.FLASH_MODEL, client_kwargs={"location": "global"},
                            retry_options=types.HttpRetryOptions(attempts=4, initial_delay=1.0, max_delay=8.0))
    text = _CONSOLE if mode == "console" else _CHAT
    # A provider function, so ADK doesn't treat the JSON braces in the text as {state} placeholders.
    return Agent(name="insights", model=model, instruction=lambda _ctx: text, tools=TOOLS,
                 description="Answers questions about Saathi's calls from the call log and drafts SOPs.",
                 generate_content_config=types.GenerateContentConfig(
                     temperature=0.2, thinking_config=types.ThinkingConfig(thinking_budget=512)))


root_agent = build_agent("chat")  # Gemini Enterprise app (deployed to Agent Runtime after approval)
