"""One Train Saathi chat (/ws/sop, docs/API.md §3b): text or voice in, SOP Manager agent replies, draft /
test / publish / rollback events out. Button messages (run_tests, publish, undo) skip the agent and call the
same actions directly, so they are instant and deterministic.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import re
import wave
from typing import Any, Awaitable, Callable

from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from app import config, flash

from . import agent as sm

log = logging.getLogger("saathi.sop_manager")

_TRANSCRIBE_SYS = """Transcribe this voice note from a customer-support agent exactly as spoken (it may mix Hindi,
Tamil, Telugu, Marathi, Bengali and English; write Indian-language words in Latin script as spoken, e.g.
Hinglish/Tanglish, keep ₹ amounts as digits). Return JSON only:
{"text": "...", "lang": "hinglish|hindi|tamil-english|tamil|telugu|marathi|bengali|english|other"}"""
_OPTIONS = re.compile(r"\n?\s*OPTIONS:\s*(.+)\s*$", re.I)
MAX_AUDIO_S = 60


def _parse(reply: str) -> tuple[str, list[str]]:
    m = _OPTIONS.search(reply)
    if not m:
        return reply.strip(), []
    opts = [o.strip(" .\"'") for o in m.group(1).split("|") if o.strip(" .\"'")][:3]
    return reply[: m.start()].strip(), opts


class SopChat:
    def __init__(self, send: Callable[[dict[str, Any]], Awaitable[None]], by: str, role: str, area: str | None):
        self.send = send
        self.ctx = sm.Ctx(by=by, role=role, via="console", area=area or None, emit=self._emit, on_test_event=self._test_event)
        sm.CTX[self.ctx.id] = self.ctx
        self.svc = InMemorySessionService()
        self.runner: Runner | None = None
        self.session_id = f"sop_{self.ctx.id}"
        self.audio = bytearray()
        self.notes: list[str] = []          # background results the agent should know on its next turn
        self.results: dict[str, list[dict[str, Any]]] = {}
        self.lock = asyncio.Lock()
        self.tok = {"in": 0, "out": 0}
        self.changes = 0                    # drafts / publishes / rollbacks emitted (decides reply kind "done")

    async def start(self) -> None:
        context = f"You are talking to {self.ctx.by} ({self.ctx.role})."
        if self.ctx.area:
            context += f" The SOP open in their editor is '{self.ctx.area}'."
        self.runner = Runner(app_name="saathi_sop_manager", agent=sm.build_agent(context), session_service=self.svc)
        await self.svc.create_session(app_name="saathi_sop_manager", user_id=self.ctx.by, session_id=self.session_id,
                                      state={"ctx_id": self.ctx.id})

    async def _emit(self, m: dict[str, Any]) -> None:
        if m.get("type") in ("draft", "published", "rolled_back"):
            self.changes += 1
        await self.send(m)

    def close(self) -> None:
        sm.CTX.pop(self.ctx.id, None)
        log.info("[sop %s] closed (Flash tokens %d in / %d out, $%.4f)", self.ctx.id, self.tok["in"], self.tok["out"],
                 flash.cost_usd(self.tok["in"], self.tok["out"]))

    # ------------------------------------------------------------ inbound
    async def handle(self, msg: dict[str, Any]) -> None:
        t, req = msg.get("type"), msg.get("req")
        try:
            if t == "say":
                await self.say((msg.get("text") or "").strip(), req)
            elif t == "audio_end":
                await self.audio_end(req)
            elif t == "run_tests":
                r = await sm.start_tests(self.ctx, msg.get("area") or self.ctx.area or "", msg.get("version"))
                if r.get("error"):
                    await self._error(req, r)
                else:
                    await self.reply(f"Running {r['test_calls']} test calls on Draft v{r['version']}. Results appear here as they finish.", "info")
            elif t == "publish":
                area = msg.get("area") or self.ctx.area or ""
                r = await sm.do_publish(self.ctx, area, msg.get("version"), override=bool(msg.get("override")),
                                        note=msg.get("note") or "")
                if r.get("error"):
                    await self._error(req, r)
                elif r.get("override"):
                    await self.reply(f"Published anyway: Live v{r['version']} of “{r['title']}” with {r['tests']}. "
                                     "Saathi uses it from the next call. Say “undo” to roll back.", "done")
                else:
                    await self.reply(f"Published. Live v{r['version']} of “{r['title']}”. Saathi uses it from the next call. "
                                     "Say “undo” to roll back.", "done")
                    self.notes.append(f"[System: the user published {area} v{r['version']} with the Publish button.]")
            elif t == "undo":
                area = msg.get("area") or self.ctx.area or ""
                r = await sm.do_undo(self.ctx, area, None)
                if r.get("error"):
                    await self._error(req, r)
                elif r["undone"] == "draft" and r.get("removed"):
                    await self.reply(f"Discarded Draft v{r['discarded_version']}. “{r['title']}” was never published, "
                                     "so the SOP is removed.", "done")
                elif r["undone"] == "draft":
                    await self.reply(f"Discarded Draft v{r['discarded_version']}. The live SOP is unchanged.", "done")
                else:
                    await self.reply(f"Undone. Live is v{r['live_version']}; v{r['discarded_version']} is no longer used.", "done")
                if not r.get("error"):
                    self.notes.append(f"[System: the user pressed Undo on {area}: {json.dumps(r)}]")
            else:
                await self.send({"type": "error", "req": req, "code": "bad_request", "message": f"unknown type '{t}'"})
        except Exception as e:
            log.exception("[sop %s] %s failed", self.ctx.id, t)
            await self.send({"type": "error", "req": req, "code": "internal", "message": f"Something went wrong ({type(e).__name__}). Try again."})

    def add_audio(self, pcm16k: bytes) -> None:
        if len(self.audio) < MAX_AUDIO_S * 16000 * 2:
            self.audio.extend(pcm16k)

    async def audio_end(self, req: str | None) -> None:
        pcm, self.audio = bytes(self.audio), bytearray()
        if len(pcm) < 16000:  # < 0.5 s
            await self.send({"type": "error", "req": req, "code": "no_audio", "message": "I didn't catch that. Hold the mic and speak, then release."})
            return
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(pcm)
        r = await flash.generate(config.FLASH_MODEL, [types.Part.from_bytes(data=buf.getvalue(), mime_type="audio/wav")],
                                 types.GenerateContentConfig(system_instruction=_TRANSCRIBE_SYS, response_mime_type="application/json",
                                                             temperature=0, thinking_config=types.ThinkingConfig(thinking_budget=0)))
        if r.usage_metadata:
            self.tok["in"] += r.usage_metadata.prompt_token_count or 0
            self.tok["out"] += r.usage_metadata.candidates_token_count or 0
        try:
            data = json.loads(r.text)
        except ValueError:
            data = {"text": (r.text or "").strip(), "lang": "other"}
        text = (data.get("text") or "").strip()
        await self.send({"type": "transcript", "req": req, "text": text, "lang": data.get("lang", "other")})
        if text:
            await self.say(text, req)

    async def say(self, text: str, req: str | None) -> None:
        if not text:
            return
        async with self.lock:  # one agent turn at a time per chat
            self.ctx.thread.append(text)
            self.ctx.request_text = " → ".join(self.ctx.thread[-4:])  # the rule + any clarifying answers
            changed_before = self.changes
            prefix = "\n".join(self.notes)
            self.notes.clear()
            msg = f"{prefix}\n{text}" if prefix else text
            said: list[str] = []
            assert self.runner
            async for ev in self.runner.run_async(user_id=self.ctx.by, session_id=self.session_id,
                                                  new_message=types.Content(role="user", parts=[types.Part(text=msg)])):
                u = ev.usage_metadata
                if u:
                    self.tok["in"] += u.prompt_token_count or 0
                    self.tok["out"] += (u.candidates_token_count or 0) + (u.thoughts_token_count or 0)
                if ev.author == "sop_manager" and ev.content and ev.content.parts:
                    said += [p.text for p in ev.content.parts if p.text and not getattr(p, "thought", False)]
            reply = " ".join(s.strip() for s in said if s.strip())
            text_out, options = _parse(reply)
            kind = ("done" if self.changes > changed_before
                    else "clarify" if options and text_out.rstrip().endswith("?") else "info")
            await self.reply(text_out or "Sorry, I couldn't work that out. Could you say it again?", kind, options)

    async def reply(self, text: str, kind: str = "info", options: list[str] | None = None) -> None:
        m: dict[str, Any] = {"type": "reply", "text": text, "kind": kind}
        if options:
            m["options"] = options
        await self.send(m)

    async def _error(self, req: str | None, r: dict[str, Any]) -> None:
        ev = {"type": "error", "req": req, "code": r.get("error", "error"), "message": r.get("message", "")}
        if r.get("tests"):  # tests_required: latest results so the panel can offer "Publish anyway"
            ev.update(tests=r["tests"], can_override=r.get("can_override", False))
        await self.send(ev)

    # ------------------------------------------------------------ test progress (from the Test Call Lab runner)
    async def _test_event(self, area: str, version: int, ev: dict[str, Any]) -> None:
        run_id = ev["run_id"]
        res = self.results.setdefault(run_id, [])
        if ev["type"] == "persona_done":
            bad = [c for c in ev.get("checks") or [] if not c["ok"]]
            res.append({"persona_id": ev["persona_id"], "name": ev["name"], "pass": bool(ev["pass"]),
                        "note": (f"{bad[0]['label']}: {bad[0]['note']}" if bad else "All checks passed")[:160]})
            await self.send({"type": "test_run", "run_id": run_id, "area": area, "version": version, "status": "running",
                             "results": list(res)})
        elif ev["type"] == "run_done":
            ok = ev["status"] == "passed"
            await self.send({"type": "test_run", "run_id": run_id, "area": area, "version": version,
                             "status": "passed" if ok else "failed", "results": list(res)})
            if ok:
                await self.reply(f"{ev['passed']} of {ev['total']} test calls passed on Draft v{version}. "
                                 "Say “publish” when you are ready.", "info", ["Publish"])
            else:
                failed = [r["name"] for r in res if not r["pass"]]
                await self.reply(f"{ev['passed']} of {ev['total']} test calls passed on Draft v{version}. "
                                 f"Failed: {', '.join(failed)}. Change the rule and I'll test again, or say “publish anyway”.",
                                 "info", ["Publish anyway"])
            self.notes.append(f"[System: tests on {area} v{version} finished: {ev['passed']}/{ev['total']} passed"
                              + ("" if ok else f"; failed: {json.dumps([r for r in res if not r['pass']], ensure_ascii=False)}") + "]")
            await sm.emit_versions(self.ctx, area)
            self.results.pop(run_id, None)


def ws_role(q: dict[str, str]) -> str:
    return "manager" if (q.get("role") or "").lower() == "manager" else "agent"

