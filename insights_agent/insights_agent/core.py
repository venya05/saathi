"""Insights logic shared by the console routes (/api/insights/*) and the ADK Insights agent (agent.py).

Reads the BigQuery call log (saathi.calls: synthetic history + every live call, via Pub/Sub) and drafts SOPs
from calls a teammate resolved. Drafts go into the normal SOP draft flow (backend/app/sops.py): never live,
tests before publish, Settings always win.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

from google.cloud import bigquery
from google.genai import types

from app import config, flash, sops, store

log = logging.getLogger("saathi.insights")

TABLE = f"`{config.PROJECT}.{config.BQ_DATASET}.{config.BQ_TABLE}`"
MAX_BYTES = 200 * 1024 * 1024  # per query; the whole table is kilobytes
_client: bigquery.Client | None = None


def bq() -> bigquery.Client:
    global _client
    if _client is None:
        _client = bigquery.Client(project=config.PROJECT)
    return _client


def _run(sql: str, params: list[Any] | None = None, limit: int = 200) -> list[dict[str, Any]]:
    job = bq().query(sql, job_config=bigquery.QueryJobConfig(query_parameters=params or [], maximum_bytes_billed=MAX_BYTES))
    out = []
    for i, row in enumerate(job.result()):
        if i >= limit:
            break
        out.append({k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in dict(row).items()})
    return out


async def query(sql: str, params: list[Any] | None = None, limit: int = 200) -> list[dict[str, Any]]:
    return await asyncio.to_thread(_run, sql, params, limit)


# ---------------------------------------------------------------- stats
async def call_stats(days: int = 7) -> dict[str, Any]:
    """This period vs the previous one of the same length (IST dates)."""
    days = max(1, min(int(days), 90))
    p = [bigquery.ScalarQueryParameter("d", "INT64", days)]
    base = f"""WITH t AS (
      SELECT *, IF(date > DATE_SUB(CURRENT_DATE('Asia/Kolkata'), INTERVAL @d DAY), 'this', 'previous') AS period
      FROM {TABLE} WHERE date > DATE_SUB(CURRENT_DATE('Asia/Kolkata'), INTERVAL 2 * @d DAY) AND source != 'smoke')"""
    totals, by_reason, by_trigger, by_lang = await asyncio.gather(
        query(base + """ SELECT period, COUNT(*) calls, COUNTIF(handled_by LIKE 'human%') handoffs,
              ROUND(100 * COUNTIF(handled_by LIKE 'human%') / COUNT(*), 1) handoff_pct,
              ROUND(100 * COUNTIF(handled_by IN ('ai', 'ai+approval')) / COUNT(*), 1) resolved_by_ai_pct,
              COUNTIF(retention_action = 'saved') saves, COUNTIF(retention_action = 'cancelled') cancels,
              SUM(revenue_saved_inr) revenue_saved_inr, APPROX_QUANTILES(median_latency_ms, 2)[OFFSET(1)] median_latency_ms,
              ROUND(AVG(cost_usd), 3) cost_per_call_usd
              FROM t GROUP BY period""", p),
        query(base + """ SELECT period, reason, COUNT(*) calls, COUNTIF(handled_by LIKE 'human%') handoffs
              FROM t GROUP BY period, reason ORDER BY period, handoffs DESC, calls DESC""", p),
        query(base + """ SELECT period, IFNULL(handoff_trigger, 'unknown') trigger, COUNT(*) handoffs
              FROM t WHERE handled_by LIKE 'human%' GROUP BY period, trigger ORDER BY period, handoffs DESC""", p),
        query(base + """ SELECT period, language, COUNT(*) calls, COUNTIF(handled_by LIKE 'human%') handoffs
              FROM t GROUP BY period, language ORDER BY period, calls DESC""", p),
    )
    return {"days": days, "totals": totals, "by_reason": by_reason, "handoff_triggers": by_trigger, "by_language": by_lang}


async def find_calls(handed_off_only: bool = True, words: str = "", days: int = 30, limit: int = 20) -> list[dict[str, Any]]:
    """Calls with their English summaries, newest first; `words` filters summaries (any word matches)."""
    ws = [w for w in re.findall(r"[a-z0-9]+", words.lower()) if len(w) > 2][:6]
    cond = ["date > DATE_SUB(CURRENT_DATE('Asia/Kolkata'), INTERVAL @d DAY)", "summary_en IS NOT NULL", "source != 'smoke'"]
    if handed_off_only:
        cond.append("handled_by LIKE 'human%'")
    params: list[Any] = [bigquery.ScalarQueryParameter("d", "INT64", max(1, min(int(days), 90)))]
    if ws:
        cond.append("(" + " OR ".join(f"LOWER(summary_en) LIKE @w{i}" for i in range(len(ws))) + ")")
        params += [bigquery.ScalarQueryParameter(f"w{i}", "STRING", f"%{w}%") for i, w in enumerate(ws)]
    return await query(f"""SELECT call_id, date, language, reason, handled_by, handoff_trigger, summary_en FROM {TABLE}
                           WHERE {' AND '.join(cond)} ORDER BY started_at DESC""", params, limit=max(1, min(int(limit), 50)))


_READ_ONLY = re.compile(r"^\s*(select|with)\b", re.I)
_FORBIDDEN = re.compile(r"\b(insert|update|delete|merge|drop|create|alter|truncate|grant|call|execute|export)\b", re.I)


async def run_sql(sql: str) -> dict[str, Any]:
    """A read-only query over the call log (only saathi.calls; 200 rows; 200 MB cap)."""
    s = sql.strip().rstrip(";")
    if ";" in s or not _READ_ONLY.match(s) or _FORBIDDEN.search(s):
        return {"error": "Only a single SELECT over the call log is allowed."}
    tables = set(re.findall(r"`?([\w-]+\.)?(\w+)\.(\w+)`?", s))
    if any(ds != config.BQ_DATASET or t not in (config.BQ_TABLE,) for _, ds, t in tables):
        return {"error": f"Only {config.BQ_DATASET}.{config.BQ_TABLE} can be queried."}
    s = re.sub(rf"`?(?:[\w-]+\.)?{config.BQ_DATASET}\.{config.BQ_TABLE}`?", TABLE, s)
    try:
        return {"rows": await query(s)}
    except Exception as e:
        return {"error": str(e)[:300]}


# ---------------------------------------------------------------- SOP drafts from human-resolved calls
_DRAFT_SYS = """You write SOPs (standard operating procedures) for Saathi, the AI phone agent of NutriPunch, an Indian
nutrition brand. From calls that a human teammate resolved, write the procedure Saathi should follow next time.
Rules:
- Steps are short imperative lines that name the tools Saathi uses (from the tool list), in order.
- Follow the Settings modes: never write that an Approval or Copilot action runs automatically; say "(Approval
  mode, as in Settings)" where it applies. Risky actions (refunds, cancellations, address changes) need an OTP first.
- Cite only policy ids from the list. Never ask for card numbers or UPI PINs.
- If an existing SOP area already covers the topic, use that area id; otherwise propose a new snake_case area id.
- used_call_ids: EVERY listed call about the topic (not a sample); the steps should reflect what teammates did
  in most of them.
Return JSON only: {"area": "...", "title": "...", "group": "Orders|Subscriptions|Returns and refunds|Sales",
"when_to_use": "...", "steps": ["..."], "allowed_tools": ["..."], "handoff_rules": ["..."],
"policies": ["POL-..."], "used_call_ids": ["..."]}"""


async def draft_sop(topic: str, by: str = "insights_agent", via: str = "console") -> dict[str, Any]:
    """Draft an SOP for `topic` from human-resolved calls and save it as a DRAFT version (SOP draft flow)."""
    topic = topic.strip()[:120]
    if not topic:
        raise sops.SopError("invalid", "topic is required")
    found = await find_calls(True, topic, days=30, limit=30)
    if not found:
        found = await find_calls(True, "", days=30, limit=30)
    cfg = await store.config_snapshot()
    rows = await sops.list_rows()
    prompt = "\n".join([
        f"Topic: {topic}",
        "Existing SOPs: " + "; ".join(f"{r['area']} ({r['title']})" for r in rows),
        "Settings modes: " + "; ".join(f"{s['key']} ({s.get('tool')}): {s['mode']}" for s in cfg["settings"].values()),
        "Tools: " + ", ".join(sorted(sops.ALL_TOOLS - {"get_sop"})),
        "Policies: " + "; ".join(f"{p['id']} {p['title']}: {p['text']}" for p in await store.all_policies()),
        "Human-resolved calls (pick the ones about the topic):",
        *[f"- {c['call_id']} ({c['date']}, {c['language']}): {c['summary_en']}" for c in found],
    ])
    r = await flash.generate(config.FLASH_MODEL, prompt, types.GenerateContentConfig(
        system_instruction=_DRAFT_SYS, response_mime_type="application/json", temperature=0.2,
        thinking_config=types.ThinkingConfig(thinking_budget=1024)))
    d = json.loads(r.text)
    used = [c for c in d.get("used_call_ids", []) if any(c == f["call_id"] for f in found)]
    area = sops.slug(d.get("area") or d.get("title") or topic)
    body = {k: d.get(k) for k in ("title", "group", "when_to_use", "steps", "allowed_tools", "handoff_rules", "policies")}
    drafted_from = {"agent": "insights", "calls": len(used), "call_ids": used, "topic": topic}
    request = f"Insights agent: draft an SOP for '{topic}' from {len(used)} human-resolved calls"
    existing = {x["area"] for x in rows}
    if area in existing:
        det = await sops.detail(area)
        if det["draft"] and det["draft"].get("source") != "insights":
            raise sops.SopError("draft_open", f"'{det['draft']['title']}' already has an open draft (v{det['draft']['version']}) "
                                              "from a teammate; publish or discard it first.", 409)
        res = await sops.save_draft(area, body, by, "agent", "insights", request, via, drafted_from)
    else:
        res = await sops.create({**body, "area": area}, by, "agent", "insights", request, via, drafted_from)
    v = res["draft"]
    log.info("insights drafted %s v%s from %d calls (%s)", area, v["version"], len(used), via)
    return {"area": area, "version": v["version"], "title": v["title"], "steps": v["steps"], "status": "draft",
            "calls": len(used), "call_ids": used, "conflicts": res["conflicts"], "diff": res["diff"],
            "tok": [(r.usage_metadata.prompt_token_count or 0) if r.usage_metadata else 0,
                    (r.usage_metadata.candidates_token_count or 0) if r.usage_metadata else 0]}
