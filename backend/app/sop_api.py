"""REST for FR8 (docs/API.md §4, "SOP Manager"): SOP versions, tests on drafts, publish, rollback, audit,
policies and glossary. Who is acting comes from headers (prototype, no auth):
X-Saathi-Role: agent | manager (default agent), X-Saathi-Name: display name (default by role).
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from . import guard, sops, store

log = logging.getLogger("saathi.sops")
router = APIRouter()
_tasks: set[asyncio.Task] = set()


def who(role: str | None, name: str | None) -> tuple[str, str]:
    r = "manager" if (role or "").lower() == "manager" else "agent"
    return (name or "").strip()[:40] or r.capitalize(), r


async def sop_error_handler(_: Request, e: sops.SopError) -> JSONResponse:
    return JSONResponse({"error": e.message, "code": e.code, **e.extra}, status_code=e.status)


class SopIn(BaseModel):
    area: str | None = None
    title: str | None = None
    group: str | None = None
    when_to_use: str | None = None
    steps: list[str] | None = None
    allowed_tools: list[str] | None = None
    handoff_rules: list[str] | None = None
    policies: list[str] | None = None


class TestIn(BaseModel):
    persona_ids: list[str] | None = None
    engine: str = "text"
    mode: str | None = None     # alias of engine: "text" | "voice"


class PublishIn(BaseModel):
    note: str | None = None
    override: bool = False      # publish although tests failed / weren't run (needs a note)


class RollbackIn(BaseModel):
    to_version: int | None = None


class PolicyIn(BaseModel):
    title: str | None = None
    text: str | None = None


class GlossaryIn(BaseModel):
    term: str | None = None
    kind: str | None = None
    note: str | None = None


# ---------------------------------------------------------------- SOPs
@router.get("/api/sops")
async def list_sops():
    return await sops.list_rows()


@router.post("/api/sops", dependencies=[Depends(guard.require_code)])
async def create_sop(body: SopIn, x_saathi_role: str | None = Header(None), x_saathi_name: str | None = Header(None)):
    by, role = who(x_saathi_role, x_saathi_name)
    return (await sops.create(body.model_dump(), by, role))["draft"]


@router.get("/api/sops/{area}")
async def get_sop(area: str):
    return await sops.detail(area)


@router.get("/api/sops/{area}/versions/{v}")
async def get_version(area: str, v: int):
    return await sops.get_version(area, v)


@router.get("/api/sops/{area}/diff")
async def get_diff(area: str, frm: str = Query("live", alias="from"), to: str = "draft"):
    new = await sops.resolve(area, to)
    if not new:
        raise sops.SopError("not_found", f"no {to} version of '{area}'", 404)
    return sops.diff(await sops.resolve(area, frm), new)


@router.put("/api/sops/{area}/draft", dependencies=[Depends(guard.require_code)])
async def save_draft(area: str, body: SopIn, x_saathi_role: str | None = Header(None), x_saathi_name: str | None = Header(None)):
    by, role = who(x_saathi_role, x_saathi_name)
    return await sops.save_draft(area, body.model_dump(), by, role)


@router.delete("/api/sops/{area}/draft", dependencies=[Depends(guard.require_code)])
async def discard_draft(area: str, x_saathi_role: str | None = Header(None), x_saathi_name: str | None = Header(None)):
    by, role = who(x_saathi_role, x_saathi_name)
    return await sops.discard_draft(area, by, role)


async def start_test(area: str, v: int, by: str, role: str, via: str = "console", persona_ids: list[str] | None = None,
                     engine: str = "text", on_event=None) -> dict[str, Any]:
    """Start a Test Call Lab run against this draft (tools dry-run) and record the result on the version."""
    from testlab import personas as tl_personas, runner as tl_runner
    doc = await sops.get_version(area, v)
    ids = persona_ids or tl_personas.for_sop(area)
    run_id = await tl_runner.start(ids, engine=engine, sop={"area": area, "version": v, "doc": doc}, by=by)
    await sops.audit(area, v, "tests_started", by, role, via, test={"run_id": run_id, "passed": False})

    async def on_progress(ev: dict[str, Any]) -> None:
        if ev["type"] == "run_done":  # record first, so a publish right after sees the result
            run = tl_runner.get(run_id)
            if run:
                await sops.record_test(area, v, run, by, role, via)
        if on_event:
            await on_event(ev)

    tl_runner.subscribe(run_id, on_progress)
    return {"run_id": run_id, "persona_ids": ids, "engine": engine}


@router.post("/api/sops/{area}/versions/{v}/test", dependencies=[Depends(guard.require_code)])
async def test_version(area: str, v: int, body: TestIn | None = None, x_saathi_role: str | None = Header(None),
                       x_saathi_name: str | None = Header(None)):
    by, role = who(x_saathi_role, x_saathi_name)
    body = body or TestIn()
    try:
        return await start_test(area, v, by, role, persona_ids=body.persona_ids, engine=(body.mode or body.engine))
    except ValueError as e:
        if type(e).__name__ == "DailyLimit":
            raise HTTPException(429, str(e))
        raise HTTPException(400, str(e))


@router.post("/api/sops/{area}/versions/{v}/publish", dependencies=[Depends(guard.require_code)])
async def publish(area: str, v: int, body: PublishIn | None = None, x_saathi_role: str | None = Header(None),
                  x_saathi_name: str | None = Header(None)):
    by, role = who(x_saathi_role, x_saathi_name)
    body = body or PublishIn()
    if body.override and not (body.note or "").strip():
        raise sops.SopError("note_required", "Publishing without passing tests needs a short note saying why.", 400)
    return await sops.publish(area, v, by, role, note=body.note or "", override=body.override)


@router.post("/api/sops/{area}/rollback", dependencies=[Depends(guard.require_code)])
async def rollback(area: str, body: RollbackIn | None = None, x_saathi_role: str | None = Header(None),
                   x_saathi_name: str | None = Header(None)):
    by, role = who(x_saathi_role, x_saathi_name)
    return await sops.rollback(area, by, role, to_version=body.to_version if body else None)


@router.get("/api/sop_audit")
async def sop_audit(area: str = "", limit: int = 50):
    return await sops.audit_list(area, limit)


# ---------------------------------------------------------------- policies
@router.get("/api/policies")
async def policies():
    return sorted(await store.all_policies(), key=lambda p: p["id"])


@router.put("/api/policies/{pid}", dependencies=[Depends(guard.require_code)])
async def put_policy(pid: str, body: PolicyIn, x_saathi_role: str | None = Header(None), x_saathi_name: str | None = Header(None)):
    by, role = who(x_saathi_role, x_saathi_name)
    return await sops.update_policy(pid, body.model_dump(), by, role)


# ---------------------------------------------------------------- glossary (doc id = slug)
@router.get("/api/glossary")
async def glossary():
    return sorted((sops.gl_public(g) for g in await store.glossary()), key=lambda g: g["term"].lower())


@router.post("/api/glossary", dependencies=[Depends(guard.require_code)])
async def add_glossary(body: GlossaryIn):
    term = (body.term or "").strip()
    if not term:
        raise sops.SopError("invalid", "term is required")
    slug = sops.gslug(term)
    if await store.get_doc("glossary", slug):
        raise sops.SopError("exists", f"'{term}' is already in the glossary", 409)
    doc = {"term": term, "type": (body.kind or "term").strip(), "note": (body.note or "").strip()}
    await store.set_doc("glossary", slug, doc)
    return sops.gl_public(doc)


@router.put("/api/glossary/{slug}", dependencies=[Depends(guard.require_code)])
async def put_glossary(slug: str, body: GlossaryIn):
    doc = await store.get_doc("glossary", slug)
    if not doc:
        raise sops.SopError("not_found", f"no glossary entry '{slug}'", 404)
    if body.kind is not None:
        doc["type"] = body.kind.strip()
    if body.note is not None:
        doc["note"] = body.note.strip()
    if body.term and body.term.strip() != doc["term"]:
        new_slug = sops.gslug(body.term)
        doc["term"] = body.term.strip()
        await store.db().collection("glossary").document(slug).delete()
        slug = new_slug
    await store.set_doc("glossary", slug, doc)
    return sops.gl_public(doc)


@router.delete("/api/glossary/{slug}", dependencies=[Depends(guard.require_code)])
async def delete_glossary(slug: str):
    if not await store.get_doc("glossary", slug):
        raise sops.SopError("not_found", f"no glossary entry '{slug}'", 404)
    await store.db().collection("glossary").document(slug).delete()
    return {"deleted": slug}
