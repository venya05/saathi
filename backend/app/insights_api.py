"""/api/insights/ask and /api/insights/draft_sop (docs/API.md §4): the Insights agent, run in-process for the
console (only Gemini Flash tokens; no Agent Runtime needed). The Gemini Enterprise app runs the same agent
(insights_agent/) deployed to Agent Runtime.
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
from pydantic import BaseModel

from insights_agent.insights_agent import agent as ins_agent, core as ins_core

from . import flash, guard

log = logging.getLogger("saathi.insights")
router = APIRouter()
_svc = InMemorySessionService()
_runner: Runner | None = None


class AskIn(BaseModel):
    question: str


class DraftIn(BaseModel):
    topic: str


def _runner_() -> Runner:
    global _runner
    if _runner is None:
        _runner = Runner(app_name="saathi_insights", agent=ins_agent.build_agent("console"), session_service=_svc)
    return _runner


def _parse(text: str) -> dict[str, Any]:
    m = re.search(r"\{.*\}", text, re.S)
    try:
        return json.loads(m.group(0)) if m else {}
    except ValueError:
        return {}


@router.post("/api/insights/ask", dependencies=[Depends(guard.require_code)])
async def ask(body: AskIn):
    q = body.question.strip()[:500]
    if not q:
        raise HTTPException(400, "question is required")
    sid = "ins_" + uuid.uuid4().hex[:8]
    s = await _svc.create_session(app_name="saathi_insights", user_id="console", session_id=sid, state={"via": "console"})
    said, tok = [], [0, 0]
    async for ev in _runner_().run_async(user_id="console", session_id=s.id,
                                         new_message=types.Content(role="user", parts=[types.Part(text=q)])):
        u = ev.usage_metadata
        if u:
            tok[0] += u.prompt_token_count or 0
            tok[1] += (u.candidates_token_count or 0) + (u.thoughts_token_count or 0)
        if ev.author == "insights" and ev.content and ev.content.parts:
            said += [p.text for p in ev.content.parts if p.text and not getattr(p, "thought", False)]
    state = (await _svc.get_session(app_name="saathi_insights", user_id="console", session_id=sid)).state
    await _svc.delete_session(app_name="saathi_insights", user_id="console", session_id=sid)
    text = " ".join(x.strip() for x in said if x.strip())
    d = _parse(text)
    sources = (["call log (BigQuery)"] if state.get("used_bq") else []) + (["SOPs"] if state.get("used_sops") else [])
    out: dict[str, Any] = {"answer_md": d.get("answer_md") or text or "I couldn't answer that from the call log.",
                           "bullets": [str(b) for b in d.get("bullets") or []][:5], "sources": sources}
    if (d.get("draft_topic") or "").strip():
        out["draft_topic"] = d["draft_topic"].strip()
    log.info("insights ask: %r -> %s (Flash %d/%d tok, $%.4f)", q[:80], out["answer_md"][:80], tok[0], tok[1],
             flash.cost_usd(*tok))
    return out


@router.post("/api/insights/draft_sop", dependencies=[Depends(guard.require_code)])
async def draft_sop(body: DraftIn):
    r = await ins_core.draft_sop(body.topic, via="console")
    log.info("insights draft_sop %r -> %s v%s (%d calls, Flash %s tok)", body.topic, r["area"], r["version"], r["calls"], r["tok"])
    return {k: r[k] for k in ("area", "version", "title", "steps", "status", "calls", "conflicts")}


