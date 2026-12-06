"""SOP versions (FR8): live + drafts + history, diffs, conflict checks, tests-before-publish, rollback,
and the `sop_audit` trail. Used by the REST API, the /ws/sop chat and the SOP Manager agent's tools.

Firestore:
  sop_versions/{area}@v{n}  every version: status live | draft | retired (+ last_test)
  sops/{area}               a copy of the LIVE version only; get_sop() reads this, so a publish applies
                            from the next call and a draft can never reach a caller
  sop_audit/*               who asked, request text, diff, test result, publish time

Rules in code (not in any prompt):
  - a publish needs a passing Test Call Lab run on that exact version (editing a draft clears its result)
  - an SOP can never grant more than Settings allow (Off tools, "without approval" for an Approval tool)
  - when limits.sop_publish_requires_manager is on, only a manager can publish
"""
from __future__ import annotations

import difflib
import logging
import re
import time
from typing import Any

from google.cloud.firestore_v1.base_query import FieldFilter

from . import store

log = logging.getLogger("saathi.sops")

FIELDS = ("title", "group", "when_to_use", "steps", "allowed_tools", "handoff_rules", "policies")
DIFF_FIELDS = ("title", "when_to_use", "allowed_tools", "handoff_rules", "policies")
ALL_TOOLS = {"get_orders", "search_policy", "update_address", "create_return", "skip_subscription", "pause_subscription", "cancel_subscription",
             "add_to_next_box", "refund_order", "send_replacement", "create_cod_order", "send_payment_link", "send_otp",
             "verify_otp", "send_followup", "create_ticket", "handoff_to_human", "get_sop"}
# A step that tries to lift a permission ("without approval", "seedha", "auto") for an Approval/Copilot tool.
_LIFT = re.compile(r"without (an? )?(approval|asking|checking)|no approval|skip(ping)? (the )?approval|bina (approval|puchhe|poochhe)"
                   r"|automatic(ally)?|\bauto\b|don'?t (ask|wait for) (a |the )?(person|supervisor|team)", re.I)
_KEEPS = re.compile(r"(approval|copilot) mode|stays in approval|with (an? )?approval|needs? (an? )?approval|after approval"
                    r"|approval rehne|as in settings", re.I)
_TOOL_WORDS = {"refund_order": r"refund", "send_replacement": r"replac", "update_address": r"address",
               "cancel_subscription": r"cancel", "create_return": r"return", "send_payment_link": r"payment link",
               "create_cod_order": r"order", "add_to_next_box": r"next box|add"}


class SopError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, extra: dict[str, Any] | None = None):
        super().__init__(message)
        self.code, self.message, self.status, self.extra = code, message, status, extra or {}


def test_state(doc: dict[str, Any]) -> dict[str, Any]:
    """Latest test result for this exact version: {tested, passed, tests_passed, tests_total, run_id, stale}."""
    t = doc.get("last_test")
    if not t:
        return {"tested": False, "passed": False, "tests_passed": None, "tests_total": None, "run_id": None}
    stale = t.get("at", 0) < doc.get("updated_at", 0)  # edited after the run: results don't apply
    return {"tested": not stale, "passed": bool(t.get("passed")) and not stale, "tests_passed": t.get("passed_count"),
            "tests_total": t.get("total"), "run_id": t.get("run_id"), "stale": stale}


def tests_words(ts: dict[str, Any]) -> str:
    if not ts["tested"]:
        return "not tested" + (" (edited after the last run)" if ts.get("stale") else "")
    return f"{ts['tests_passed']} of {ts['tests_total']} tests passing"


def now_ms() -> int:
    return int(time.time() * 1000)


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:48]


def vid(area: str, v: int) -> str:
    return f"{area}@v{v}"


# ---------------------------------------------------------------- reads
async def versions(area: str) -> list[dict[str, Any]]:
    q = store.db().collection("sop_versions").where(filter=FieldFilter("area", "==", area))
    return sorted([d.to_dict() async for d in q.stream()], key=lambda x: x["version"])


async def all_versions() -> list[dict[str, Any]]:
    return [d.to_dict() async for d in store.db().collection("sop_versions").stream()]


def _meta(v: dict[str, Any]) -> dict[str, Any]:
    return {k: v.get(k) for k in ("version", "status", "created_by", "created_at", "published_at", "request_text", "source",
                                  "last_test", "published_by", "published_with_override", "tests_passed", "tests_total",
                                  "tests_label", "override_note")}


def _split(vs: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    live = next((v for v in vs if v["status"] == "live"), None)
    drafts = [v for v in vs if v["status"] == "draft" and (live is None or v["version"] > live["version"])]
    return live, (drafts[-1] if drafts else None)


async def list_rows() -> list[dict[str, Any]]:
    by_area: dict[str, list[dict[str, Any]]] = {}
    for v in await all_versions():
        by_area.setdefault(v["area"], []).append(v)
    rows = []
    for area, vs in by_area.items():
        vs.sort(key=lambda x: x["version"])
        live, draft = _split(vs)
        head = draft or live or vs[-1]
        rows.append({"area": area, "title": head.get("title", area), "group": head.get("group", "Other"),
                     "live_version": live["version"] if live else None, "draft_version": draft["version"] if draft else None,
                     "status": "draft" if draft else "live",
                     "updated_at": max((v.get("published_at") or v.get("created_at") or 0) for v in vs)})
    return sorted(rows, key=lambda r: (r["group"], r["title"]))


async def detail(area: str) -> dict[str, Any]:
    vs = await versions(area)
    if not vs:
        raise SopError("not_found", f"no SOP '{area}'", 404)
    live, draft = _split(vs)
    return {"live": live, "draft": draft, "history": [_meta(v) for v in reversed(vs)]}


async def get_version(area: str, v: int) -> dict[str, Any]:
    doc = await store.get_doc("sop_versions", vid(area, v))
    if not doc:
        raise SopError("not_found", f"no version {area}@v{v}", 404)
    return doc


async def resolve(area: str, which: str | int | None) -> dict[str, Any] | None:
    """'live' | 'draft' | version number -> the version (None when that slot is empty)."""
    if which in (None, "", "draft", "live"):
        d = await detail(area)
        return d["live"] if which == "live" else d["draft"]
    return await get_version(area, int(which))


# ---------------------------------------------------------------- diff + conflicts
def diff(old: dict[str, Any] | None, new: dict[str, Any]) -> dict[str, Any]:
    a, b = list((old or {}).get("steps") or []), list(new.get("steps") or [])
    steps: list[dict[str, Any]] = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if op == "equal":
            steps += [{"op": "same", "text": t} for t in b[j1:j2]]
        elif op == "replace":
            steps += _pair(a[i1:i2], b[j1:j2])
        elif op == "insert":
            steps += [{"op": "added", "text": t} for t in b[j1:j2]]
        elif op == "delete":
            steps += [{"op": "removed", "text": t} for t in a[i1:i2]]
    fields = [{"field": f, "before": (old or {}).get(f), "after": new.get(f)}
              for f in DIFF_FIELDS if old is None or (old.get(f) or None) != (new.get(f) or None)]
    return {"area": new["area"], "from_version": old["version"] if old else None, "to_version": new.get("version"),
            "steps": steps, "fields": fields}


def _pair(olds: list[str], news: list[str]) -> list[dict[str, Any]]:
    """Within a replaced block, a new step 'changed' an old one only if they are similar; else added/removed."""
    out: list[dict[str, Any]] = []
    i = 0
    for n in news:
        best, best_r = None, 0.55
        for k in range(i, len(olds)):
            r = difflib.SequenceMatcher(a=olds[k].lower(), b=n.lower()).ratio()
            if r > best_r:
                best, best_r = k, r
        if best is None:
            out.append({"op": "added", "text": n})
            continue
        out += [{"op": "removed", "text": o} for o in olds[i:best]]
        out.append({"op": "changed", "text": n, "old_text": olds[best]})
        i = best + 1
    out += [{"op": "removed", "text": o} for o in olds[i:]]
    return out


async def conflicts(doc: dict[str, Any]) -> list[dict[str, Any]]:
    """What in this SOP clashes with Settings, integrations or policies. Blocking ones prevent publish."""
    cfg = await store.config_snapshot()
    rows_by_tool: dict[str, list[dict[str, Any]]] = {}
    for r in cfg["settings"].values():
        rows_by_tool.setdefault(r.get("tool", r["key"]), []).append(r)
    connector_of = {t: i for i in cfg["integrations"].values() for t in i.get("tools", [])}
    policy_ids = {p["id"] for p in await store.all_policies()}
    text = " ".join(doc.get("steps") or []) + " " + doc.get("when_to_use", "")
    out: list[dict[str, Any]] = []
    for tool in doc.get("allowed_tools") or []:
        if tool not in ALL_TOOLS:
            out.append({"kind": "tool_missing", "message": f"There is no tool '{tool}'.", "blocking": True})
            continue
        rows = rows_by_tool.get(tool, [])
        if rows and all(r["mode"] == "off" for r in rows):
            out.append({"kind": "settings", "action_key": rows[0]["key"], "blocking": True,
                        "message": f"'{rows[0]['label']}' is Off in Settings, so this SOP can't use {tool}."})
        gated = [r for r in rows if r["mode"] in ("approval", "copilot")]
        if gated and len(gated) < len([r for r in rows if r["mode"] != "off"]):
            out.append({"kind": "settings", "action_key": gated[0]["key"], "blocking": False,
                        "message": f"{tool} is rule-based in Settings (e.g. '{gated[0]['label']}' is "
                                   f"{gated[0]['mode'].title()}); Settings decide each call, not the SOP."})
        elif gated:
            r = gated[0]
            word = _TOOL_WORDS.get(tool)
            lifted = [s for s in (doc.get("steps") or []) if _LIFT.search(s) and not _KEEPS.search(s)
                      and (not word or re.search(word, s, re.I))]
            mode = "Approval" if r["mode"] == "approval" else "Copilot"
            if lifted:
                out.append({"kind": "settings", "action_key": r["key"], "blocking": True,
                            "message": f"'{r['label']}' is in {mode} mode in Settings; an SOP can't make it Auto "
                                       f"(\"{lifted[0][:80]}\"). Saathi will still ask a person."})
            else:
                out.append({"kind": "settings", "action_key": r["key"], "blocking": False,
                            "message": f"'{r['label']}' runs in {mode} mode (Settings), so a person approves it on each call."})
        conn = connector_of.get(tool)
        if conn and not conn.get("connected", True):
            out.append({"kind": "tool_missing", "blocking": False,
                        "message": f"{conn['name']} is disconnected, so {tool} is unavailable until it is reconnected."})
    for pid in doc.get("policies") or []:
        if pid not in policy_ids:
            out.append({"kind": "policy", "policy_id": pid, "blocking": True, "message": f"Policy {pid} does not exist."})
    if re.search(r"card number|cvv|upi pin", text, re.I):
        out.append({"kind": "policy", "blocking": True, "message": "Saathi must never ask for card numbers or UPI PINs."})
    return out


# ---------------------------------------------------------------- audit
async def audit(area: str, version: int, action: str, by: str, role: str, via: str = "console",
                request_text: str | None = None, diff_: dict[str, Any] | None = None,
                test: dict[str, Any] | None = None, extra: dict[str, Any] | None = None) -> None:
    entry = {"ts": now_ms(), "area": area, "version": version, "action": action, "by": by, "role": role, "via": via}
    entry.update({k: v for k, v in (extra or {}).items() if v is not None})
    if request_text:
        entry["request_text"] = request_text[:1000]
    if diff_:
        entry["diff"] = diff_
    if test:
        entry["test"] = test
    log.info("SOP_AUDIT %s %s@v%s by %s (%s, %s)", action, area, version, by, role, via)
    await store.add_doc("sop_audit", entry)


async def audit_list(area: str = "", limit: int = 50) -> list[dict[str, Any]]:
    q = store.db().collection("sop_audit").order_by("ts", direction="DESCENDING").limit(300)
    rows = [d.to_dict() async for d in q.stream()]
    return [r for r in rows if not area or r["area"] == area][:limit]


# ---------------------------------------------------------------- writes
def _clean(inp: dict[str, Any], base: dict[str, Any] | None) -> dict[str, Any]:
    out = {f: (base or {}).get(f) for f in FIELDS}
    for f in FIELDS:
        if inp.get(f) is not None:
            out[f] = inp[f]
    for f in ("steps", "allowed_tools", "handoff_rules", "policies"):
        out[f] = [str(x).strip() for x in (out.get(f) or []) if str(x).strip()]
    out["title"] = (out.get("title") or "").strip() or "Untitled SOP"
    out["group"] = out.get("group") or "Other"
    out["when_to_use"] = (out.get("when_to_use") or "").strip()
    if not out["steps"]:
        raise SopError("invalid", "an SOP needs at least one step")
    return out


async def save_draft(area: str, inp: dict[str, Any], by: str, role: str, source: str = "editor",
                     request_text: str | None = None, via: str = "console",
                     drafted_from: dict[str, Any] | None = None, create: bool = False) -> dict[str, Any]:
    """Create the next draft version, or update the open draft. Never touches the live version."""
    vs = await versions(area)
    if create and vs:
        raise SopError("exists", f"an SOP '{area}' already exists", 409)
    if not create and not vs:
        raise SopError("not_found", f"no SOP '{area}'", 404)
    live, draft = _split(vs)
    base = draft or live or (vs[-1] if vs else None)
    body = _clean(inp, base)
    if draft:
        v = draft["version"]
    else:
        # A rolled-back version gives its number back (demo: Live v1 -> Draft v2 again, not v3). Its content moves
        # to sop_versions_archive and the sop_audit trail keeps the record, so nothing is lost.
        v = max((x["version"] for x in vs if not x.get("rolled_back_at")), default=0) + 1
        for x in vs:
            if x.get("rolled_back_at") and x["version"] >= v:
                await store.set_doc("sop_versions_archive", f"{x['id']}~{x['rolled_back_at']}", x)
                await store.db().collection("sop_versions").document(x["id"]).delete()
    doc = {**body, "area": area, "id": vid(area, v), "version": v, "status": "draft", "created_by": by, "source": source,
           "created_at": draft["created_at"] if draft else now_ms(), "updated_at": now_ms()}
    if request_text:
        doc["request_text"] = request_text[:1000]
    if drafted_from:
        doc["drafted_from"] = drafted_from
    # any change invalidates an earlier test result: tests must run on exactly what gets published
    await store.set_doc("sop_versions", doc["id"], doc)
    d = diff(live, doc)
    cs = await conflicts(doc)
    await audit(area, v, "draft_saved", by, role, via, request_text, d)
    return {"draft": doc, "diff": d, "conflicts": cs}


async def create(inp: dict[str, Any], by: str, role: str, source: str = "editor", request_text: str | None = None,
                 via: str = "console", drafted_from: dict[str, Any] | None = None) -> dict[str, Any]:
    area = slug(inp.get("area") or inp.get("title") or "")
    if not area:
        raise SopError("invalid", "title is required")
    if await versions(area):
        raise SopError("exists", f"an SOP '{area}' already exists", 409)
    return await save_draft(area, inp, by, role, source, request_text, via, drafted_from, create=True)


async def record_test(area: str, version: int, run: dict[str, Any], by: str, role: str, via: str = "console") -> None:
    """Called when a Test Call Lab run on this draft finishes."""
    doc = await store.get_doc("sop_versions", vid(area, version))
    if not doc:
        return
    if doc.get("updated_at", 0) > run["created_at"]:  # edited while the tests ran: result doesn't apply
        return
    passed = run["passed"] == run["total"] and run["status"] == "passed"
    test = {"run_id": run["run_id"], "passed": passed, "passed_count": run["passed"], "total": run["total"], "at": now_ms()}
    await store.update_doc("sop_versions", vid(area, version), {"last_test": test})
    await audit(area, version, "tests_run", by, role, via, test={"run_id": run["run_id"], "passed": passed})


async def publish(area: str, version: int, by: str, role: str, via: str = "console", note: str = "",
                  override: bool = False) -> dict[str, Any]:
    """Publish a draft. Normally needs a passing test run on this exact version; with override=True (and a note)
    it publishes anyway and records the test state + note on the version and in sop_audit."""
    doc = await get_version(area, version)
    if doc["status"] == "live":
        raise SopError("already_live", f"v{version} is already live", 409)
    if doc["status"] != "draft":
        raise SopError("not_draft", f"v{version} is {doc['status']}; only a draft can be published", 409)
    limits = (await store.config_snapshot())["limits"]
    if limits.get("sop_publish_requires_manager") and role != "manager":
        raise SopError("needs_manager", "A manager has to publish SOP changes (Settings). Ask a manager to publish it.", 403)
    tst = test_state(doc)
    if not tst["passed"] and not override:
        raise SopError("tests_required", ("Tests on this draft did not all pass" if tst["tested"] else
                                          "This draft has not been tested") +
                       f" ({tests_words(tst)}). Run the tests, or publish anyway with override and a note.", 409,
                       extra={"tests": tst, "can_override": True})
    blocking = [c for c in await conflicts(doc) if c["blocking"]]
    if blocking:
        raise SopError("conflict", blocking[0]["message"], 409)
    vs = await versions(area)
    live, _ = _split(vs)
    ts = now_ms()
    for v in vs:  # older drafts and the old live version retire
        if v["version"] != version and v["status"] in ("live", "draft") and v["version"] < version:
            await store.update_doc("sop_versions", v["id"], {"status": "retired"})
    now = ts
    tstate = test_state(doc)
    forced = not tstate["passed"]
    new_live = {**doc, "status": "live", "published_at": now, "published_by": by,
                "tests_passed": tstate["tests_passed"] if tstate["tested"] else None,
                "tests_total": tstate["tests_total"] if tstate["tested"] else None,
                "tests_label": tests_words(tstate), "published_with_override": forced}
    if note:
        new_live["publish_note"] = note[:300]
    if forced:
        new_live["override_note"] = (note or "").strip()[:300]
    await store.set_doc("sop_versions", doc["id"], new_live)
    await store.set_doc("sops", area, new_live)  # get_sop reads this from the next call
    if not forced:
        summary = f"Published ({tests_words(tstate)}) by {by}"
    elif tstate["tested"]:
        summary = f"Published with {tests_words(tstate)} by {by}"
    else:
        summary = f"Published without tests by {by}"
    await audit(area, version, "published", by, role, via, doc.get("request_text"), diff(live, new_live),
                test={"run_id": tstate["run_id"], "passed": tstate["passed"], "tests_passed": new_live["tests_passed"],
                      "tests_total": new_live["tests_total"], "label": tests_words(tstate)},
                extra={"override": forced, "override_note": new_live.get("override_note"), "summary": summary})
    return new_live


async def rollback(area: str, by: str, role: str, via: str = "console", to_version: int | None = None) -> dict[str, Any]:
    """Make an earlier version live again (default: the one live before the current one)."""
    vs = await versions(area)
    live, _ = _split(vs)
    if not live:
        raise SopError("not_found", f"'{area}' has no live version", 404)
    if to_version is None:
        older = [v for v in vs if v["version"] < live["version"] and v.get("published_at")]
        if not older:
            raise SopError("no_previous", f"v{live['version']} is the first published version; nothing to roll back to", 409)
        target = older[-1]
    else:
        target = next((v for v in vs if v["version"] == to_version), None)
        if not target or not target.get("published_at"):
            raise SopError("not_found", f"v{to_version} was never published", 404)
    if target["version"] == live["version"]:
        raise SopError("already_live", f"v{to_version} is already live", 409)
    if limits_need_manager(await store.config_snapshot()) and role != "manager":
        raise SopError("needs_manager", "A manager has to roll back SOPs (Settings).", 403)
    ts = now_ms()
    await store.update_doc("sop_versions", live["id"], {"status": "retired", "rolled_back_at": ts})
    restored = {**target, "status": "live", "restored_at": ts, "restored_by": by}
    await store.set_doc("sop_versions", target["id"], restored)
    await store.set_doc("sops", area, restored)
    await audit(area, target["version"], "rolled_back", by, role, via,
                request_text=f"v{live['version']} -> v{target['version']}")
    return {"live": restored, "discarded_version": live["version"]}


def limits_need_manager(cfg: dict[str, Any]) -> bool:
    return bool(cfg["limits"].get("sop_publish_requires_manager"))


async def discard_draft(area: str, by: str, role: str, via: str = "console") -> dict[str, Any]:
    vs = await versions(area)
    _, draft = _split(vs)
    if not draft:
        raise SopError("not_found", f"'{area}' has no open draft", 404)
    await store.db().collection("sop_versions").document(draft["id"]).delete()
    await audit(area, draft["version"], "draft_discarded", by, role, via)
    # A brand-new SOP (never published, no other versions) is gone once its only draft is discarded.
    removed = not [v for v in vs if v["id"] != draft["id"]]
    return {"discarded_version": draft["version"], "removed": removed, "title": draft.get("title", area)}


async def undo(area: str, by: str, role: str, via: str = "console") -> dict[str, Any]:
    """"Undo the last change": discard the open draft if there is one, else roll back the last publish."""
    _, draft = _split(await versions(area))
    if draft:
        r = await discard_draft(area, by, role, via)
        return {"undone": "draft", **r}
    r = await rollback(area, by, role, via)
    return {"undone": "publish", "live_version": r["live"]["version"], "discarded_version": r["discarded_version"]}


# ---------------------------------------------------------------- policies + glossary (CRUD for the SOPs page)
def gslug(term: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", term.lower()).strip("-")


def gl_public(g: dict[str, Any]) -> dict[str, Any]:
    return {"slug": gslug(g["term"]), "term": g["term"], "kind": g.get("kind") or g.get("type") or "term",
            "note": g.get("note", "")}


async def update_policy(pid: str, patch: dict[str, Any], by: str, role: str) -> dict[str, Any]:
    doc = await store.get_doc("policies", pid)
    if not doc:
        raise SopError("not_found", f"no policy {pid}", 404)
    upd = {k: str(v).strip() for k, v in patch.items() if k in ("title", "text") and v is not None and str(v).strip()}
    if not upd:
        raise SopError("invalid", "nothing to change (title, text)")
    upd["updated_at"] = now_ms()
    await store.update_doc("policies", pid, upd)
    store._cdrop("policies")  # search_policy cache
    await store.add_doc("sop_audit", {"ts": upd["updated_at"], "area": f"policy:{pid}", "version": 0, "action": "policy_updated",
                                      "by": by, "role": role, "via": "console", "request_text": str(upd)[:500]})
    return {**doc, **upd}
