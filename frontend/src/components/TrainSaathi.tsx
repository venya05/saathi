// "Train Saathi" chat panel (FR8, UI_SPEC screen 8 addition). Talks to the SOP Manager over /ws/sop.
import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { Link } from 'react-router-dom'
import { MicCapture } from '../lib/audio'
import PublishAnyway from './PublishAnyway'
import CallYourself from './CallYourself'
import { useSandboxRuns } from '../lib/sandbox'
import { api } from '../lib/ws'
import type { TestRun } from '../pages/TestLab'
import { getCode, requestCode } from '../lib/access'
import { useIdentity } from '../lib/identity'
import { WS_ACCESS_CODE, WS_DAILY_LIMIT } from '../lib/ws'
import { connectSop, overrideLabel, type TestsState, type Conflict, type PersonaResult, type SopDiff, type SopServerMsg, type SopSocket, type SopVersionMeta } from '../lib/sop'

type Entry =
  | { k: 'me'; text: string; voice?: boolean }
  | { k: 'reply'; text: string; kind: 'clarify' | 'info' | 'done'; options?: string[] }
  | { k: 'draft'; diff: SopDiff; conflicts: Conflict[] }
  | { k: 'test'; run_id: string; version: number; status: 'running' | 'passed' | 'failed'; results: PersonaResult[]; you?: string }  // you = a sandbox call by this person
  | { k: 'published'; version: number; note?: string; label?: string | null; overrideNote?: string }
  | { k: 'rolled_back'; live_version: number; discarded_version: number }
  | { k: 'error'; message: string }

type Props = {
  area: string | null                  // SOP open in the editor
  title?: string
  draftVersion: number | null
  history: SopVersionMeta[]
  onChange: (area: string) => void     // a draft/publish/rollback happened: reload the editor
}

const smallBtn: CSSProperties = { minHeight: 40, padding: '0 12px', borderRadius: 10, font: "600 13px 'Inter', sans-serif" }
const FIELD_LABEL: Record<string, string> = { title: 'Title', when_to_use: 'When to use', allowed_tools: 'Allowed tools', handoff_rules: 'Hand to a person when', policies: 'Policies cited' }
const when = (ts?: number) => (ts ? new Date(ts).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }) : '')
const who = (by: string) => (by === 'seed' ? 'Setup' : by === 'insights_agent' ? 'Insights agent' : by.replace(/^sop_manager:/, '') + (by.startsWith('sop_manager:') ? ' via SOP Manager' : ''))

export default function TrainSaathi({ area, title, draftVersion, history: initialHistory, onChange }: Props) {
  const me = useIdentity()
  const [log, setLog] = useState<Entry[]>([])
  const [history, setHistory] = useState<{ area: string | null; items: SopVersionMeta[] } | null>(null)
  const [conn, setConn] = useState<'connecting' | 'open' | 'closed'>('connecting')
  const [gen, setGen] = useState(0)  // bump to reconnect (after the demo access code is entered)
  const [anyway, setAnyway] = useState<{ area: string; version: number; tests: TestsState } | null>(null)  // "Publish anyway?"
  const [closed, setClosed] = useState<{ access: boolean; text: string } | null>(null)  // why the socket closed
  const [text, setText] = useState('')
  const [recording, setRecording] = useState(false)
  const [micErr, setMicErr] = useState<string | null>(null)
  const [lastArea, setLastArea] = useState<string | null>(area)
  const sock = useRef<SopSocket | null>(null)
  const mic = useRef<MicCapture | null>(null)
  const scroller = useRef<HTMLDivElement>(null)
  const areaRef = useRef(area)
  const changeRef = useRef(onChange)
  const draftRef = useRef(draftVersion)
  useEffect(() => { areaRef.current = area; changeRef.current = onChange; draftRef.current = draftVersion })

  useEffect(() => {
    let refused = ''
    let lastError = ''  // the server's last `error` text, shown if it then closes without a reason
    let gone = false    // this socket was replaced or the panel unmounted: ignore its late events
    const sentCode = !!getCode()  // a 4401 after sending a code means the code is wrong
    const s = connectSop(areaRef.current, {
      onState: (st) => { if (gone) return; setConn(st); if (st !== 'closed') setClosed(null) },
      onClose: ({ code, reason }) => {
        if (gone) return
        if (code === WS_ACCESS_CODE) {
          const text = (sentCode ? 'That code did not work. ' : '') + (refused || 'This demo needs an access code.')
          setClosed({ access: true, text })
          void requestCode(text).then((c) => { if (c) setGen((g) => g + 1) })
        } else {
          setClosed({ access: false, text: closeText(code, reason, lastError) })
        }
      },
      onMessage: (m: SopServerMsg) => {
        switch (m.type) {
          case 'transcript': setLog((l) => [...l, { k: 'me', text: m.text, voice: true }]); break
          // kind "done" = this turn saved, published, rolled back or discarded something: refresh the SOP on screen.
          case 'reply': setLog((l) => [...l, { k: 'reply', text: m.text, kind: m.kind, options: m.options }]); if (m.kind === 'done' && areaRef.current) changeRef.current(areaRef.current); break
          case 'draft': setLog((l) => [...l, { k: 'draft', diff: m.diff, conflicts: m.conflicts }]); changeRef.current(m.area); break
          case 'test_run':
            setLog((l) => {
              const e: Entry = { k: 'test', run_id: m.run_id, version: m.version, status: m.status, results: m.results }
              const i = l.findIndex((x) => x.k === 'test' && x.run_id === m.run_id)
              return i < 0 ? [...l, e] : l.map((x, j) => (j === i ? e : x))
            })
            if (m.status !== 'running') changeRef.current(m.area)
            break
          case 'published': setLog((l) => [...l, { k: 'published', version: m.version, note: m.note, label: overrideLabel(m), overrideNote: m.override_note }]); changeRef.current(m.area); break
          case 'rolled_back': setLog((l) => [...l, { k: 'rolled_back', live_version: m.live_version, discarded_version: m.discarded_version }]); changeRef.current(m.area); break
          // Sent after any change, including a discarded draft (which has no message of its own): reload the editor.
          case 'draft_discarded': case 'removed': changeRef.current(m.area); break
          case 'versions': setHistory({ area: m.area, items: m.history }); changeRef.current(m.area); break
          case 'error':
            if (m.code === 'access_code') { refused = m.message; break }
            // Publish refused because tests failed / never ran: ask "Publish anyway?" with the server's numbers.
            if (m.code === 'tests_required' && m.can_override && m.tests && areaRef.current && draftRef.current) {
              setAnyway({ area: areaRef.current, version: draftRef.current, tests: m.tests }); break
            }
            lastError = m.message
            setLog((l) => [...l, { k: 'error', message: errorText(m.code, m.message) }]); break
        }
      },
    })
    sock.current = s
    return () => { gone = true; s.close(); mic.current?.stop() }
  }, [gen])

  // A sandbox call on this SOP started in another tab: show it in the chat and poll until it is scored.
  const mounted = useRef(true)
  useEffect(() => { mounted.current = true; return () => { mounted.current = false } }, [])
  useSandboxRuns((r) => {
    if (r.area && r.area !== areaRef.current) return
    const upsert = (e: Extract<Entry, { k: 'test' }>) => setLog((l) => {
      const i = l.findIndex((x) => x.k === 'test' && x.run_id === e.run_id)
      return i < 0 ? [...l, e] : l.map((x, j) => (j === i ? e : x))
    })
    const base = { k: 'test' as const, run_id: r.run_id, version: r.version ?? 0, you: r.customer || 'you' }
    upsert({ ...base, status: 'running', results: [] })
    const poll = async () => {
      if (!mounted.current) return
      try {
        const run = await api<TestRun>(`/api/testlab/runs/${r.run_id}`)
        const results = run.results.filter((x) => x.pass != null).map((x) => ({
          persona_id: x.persona_id, name: x.name ?? 'You', pass: !!x.pass,
          note: x.checks.filter((c) => !c.ok).map((c) => c.label).join('; ') || undefined,
        }))
        const st = run.status === 'running' || run.status === 'queued' ? 'running' : results.length && results.every((x) => x.pass) ? 'passed' : 'failed'
        upsert({ ...base, status: st, results })
        if (st === 'running') window.setTimeout(() => void poll(), 3000)
      } catch { window.setTimeout(() => void poll(), 5000) }
    }
    void poll()
  })

  async function enterCode() {
    const c = await requestCode(closed?.text)
    if (c) setGen((g) => g + 1)
  }

  useEffect(() => { scroller.current?.scrollTo({ top: scroller.current.scrollHeight, behavior: 'smooth' }) }, [log])

  // The editor switched SOPs: the socket's history belongs to the old one.
  if (area !== lastArea) { setLastArea(area); setHistory(null) }
  const versions = history && history.area === area ? history.items : initialHistory

  function say(t: string) {
    const v = t.trim()
    if (!v) return
    setLog((l) => [...l, { k: 'me', text: v }])
    sock.current?.send({ type: 'say', text: v })
    setText('')
  }

  async function toggleMic() {
    setMicErr(null)
    if (recording) {
      mic.current?.stop(); mic.current = null
      setRecording(false)
      sock.current?.send({ type: 'audio_end' })
      return
    }
    const m = new MicCapture()   // created inside the click, before any await
    try {
      await m.start((pcm) => sock.current?.sendAudio(pcm), () => {})
      mic.current = m
      setRecording(true)
    } catch (e) {
      m.stop()
      setMicErr(`Microphone unavailable: ${(e as Error).message}`)
    }
  }

  const lastTest = [...log].reverse().find((e): e is Extract<Entry, { k: 'test' }> => e.k === 'test' && !e.you)
  const testing = lastTest?.status === 'running'

  return (
    <section aria-label="Train Saathi chat" style={{ flex: '1 1 340px', minWidth: 0, background: '#fff', border: '1px solid var(--line)', borderRadius: 16, padding: 16, display: 'flex', flexDirection: 'column', gap: 12 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 8 }}>
        <h2 style={{ margin: 0, fontSize: 18 }}>Train Saathi</h2>
        <span style={{ fontSize: 12, color: conn === 'open' ? 'var(--green)' : 'var(--maroon)' }}>{conn === 'open' ? '● SOP Manager ready' : conn === 'connecting' ? '● Connecting…' : closed?.access ? '● Access code needed' : '● Not connected'}</span>
      </div>
      <p style={{ margin: 0, fontSize: 13, color: 'var(--muted)' }}>Say or type a new rule in any language. Changes go into a draft; nothing is live until tests pass and you publish.</p>

      <div ref={scroller} role="log" aria-live="polite" style={{ display: 'flex', flexDirection: 'column', gap: 10, maxHeight: 520, minHeight: 160, overflowY: 'auto', padding: '2px 2px 4px' }}>
        {log.length === 0 && (
          <div style={{ fontSize: 13, color: 'var(--muted)', background: 'var(--tint-grey)', borderRadius: 12, padding: 12 }}>
            Try: “Jab customer bole parcel damaged hai aur amount ₹500 se kam hai, photo mat maango, seedha replacement bhej do.”
          </div>
        )}
        {log.map((e, i) => <EntryView key={i} e={e} last={i === log.length - 1} onOption={say} />)}
        {conn === 'closed' && (closed?.access ? (
          <div role="alert" style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: 8, fontSize: 13, color: 'var(--maroon)', background: 'var(--tint-saffron)', borderRadius: 12, padding: 12 }}>
            <div><strong>Enter access code to connect.</strong> {closed.text}</div>
            <button type="button" onClick={() => void enterCode()}
              style={{ minHeight: 40, padding: '0 14px', border: 0, borderRadius: 10, background: 'var(--navy)', color: '#fff', font: "600 14px 'Inter', sans-serif", cursor: 'pointer' }}>
              Enter access code
            </button>
          </div>
        ) : (
          <div role="alert" style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-start', gap: 8, fontSize: 13, color: 'var(--maroon)' }}>
            <div>The SOP Manager is not connected{closed ? `: ${closed.text}` : '.'} You can still edit and publish SOPs in the editor.</div>
            <button type="button" onClick={() => setGen((g) => g + 1)}
              style={{ minHeight: 36, padding: '0 12px', border: '1px solid #9AA1B2', borderRadius: 10, background: '#fff', color: '#3A4152', font: "600 13px 'Inter', sans-serif", cursor: 'pointer' }}>
              Try again
            </button>
          </div>
        ))}
      </div>

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
        <button type="button" disabled={!area || !draftVersion || testing || conn !== 'open'} onClick={() => area && draftVersion && sock.current?.send({ type: 'run_tests', area, version: draftVersion })}
          style={{ ...smallBtn, border: '1px solid var(--navy)', background: '#fff', color: 'var(--navy)' }}>{testing ? 'Testing…' : 'Run tests'}</button>
        <CallYourself label="Test by calling yourself" target={{ area, version: draftVersion }} disabled={!area}
          note={draftVersion ? `Saathi uses Draft v${draftVersion} of this SOP, for your call only.` : 'Saathi uses the live version of this SOP.'}
          style={{ ...smallBtn, border: '1px solid var(--navy)', background: '#fff', color: 'var(--navy)' }} />
        <button type="button" disabled={!area || !draftVersion || testing || conn !== 'open'} onClick={() => area && draftVersion && sock.current?.send({ type: 'publish', area, version: draftVersion })}
          style={{ ...smallBtn, border: 0, background: 'var(--green)', color: '#fff' }}>Publish</button>
        <button type="button" disabled={!area || conn !== 'open'} onClick={() => area && sock.current?.send({ type: 'undo', area })}
          style={{ ...smallBtn, border: '1px solid #9AA1B2', background: '#fff', color: '#3A4152' }}>Undo last change</button>
      </div>

      <form onSubmit={(e) => { e.preventDefault(); say(text) }} style={{ display: 'flex', gap: 8, alignItems: 'center', border: '1px solid #C3CADB', borderRadius: 14, padding: 6 }}>
        <button type="button" onClick={toggleMic} disabled={conn !== 'open'} aria-pressed={recording} aria-label={recording ? 'Stop and send voice' : 'Speak a rule'}
          style={{ flexShrink: 0, width: 44, height: 44, borderRadius: '50%', border: 0, background: recording ? 'var(--red)' : 'var(--saffron)', color: recording ? '#fff' : 'var(--navy)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          {recording ? <span style={{ width: 14, height: 14, borderRadius: 3, background: '#fff' }} /> : <MicIcon />}
        </button>
        <label htmlFor="train-input" style={{ position: 'absolute', width: 1, height: 1, overflow: 'hidden', clip: 'rect(0 0 0 0)' }}>Tell Saathi a rule</label>
        <input id="train-input" value={text} onChange={(e) => setText(e.target.value)} placeholder={recording ? 'Listening… tap the button to send' : 'Type a rule, any language…'}
          disabled={recording} style={{ flex: 1, minWidth: 0, minHeight: 40, border: 0, outline: 'none', font: "14px 'Inter', sans-serif" }} />
        <button type="submit" disabled={!text.trim() || conn !== 'open'} style={{ ...smallBtn, minHeight: 44, border: 0, background: 'var(--navy)', color: '#fff' }}>Send</button>
      </form>
      {micErr && <div role="alert" style={{ fontSize: 12, color: 'var(--red-2)' }}>{micErr}</div>}
      <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: -4 }}>Speaking as {me.name}{title ? ` · editing “${title}”` : ''}</div>

      <div style={{ borderTop: '1px solid #EEF0F4', paddingTop: 12 }}>
        <h3 style={{ margin: '0 0 8px', fontSize: 13, fontWeight: 600, color: 'var(--muted)', letterSpacing: '0.04em', textTransform: 'uppercase' }}>Version history</h3>
        <ul style={{ listStyle: 'none', margin: 0, padding: 0, display: 'flex', flexDirection: 'column', gap: 8 }}>
          {versions.map((v) => (
            <li key={v.version} style={{ fontSize: 13 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                <span><strong>v{v.version}</strong> <StatusTag s={v.status} /> · {who(v.created_by)}</span>
                <span style={{ color: 'var(--muted)', whiteSpace: 'nowrap' }}>{when(v.published_at ?? v.created_at)}</span>
              </div>
              {v.request_text && <div style={{ color: '#3A4152', marginTop: 2 }}>“{v.request_text}”</div>}
              {overrideLabel(v) && <div style={{ color: 'var(--saffron-ink-2)', fontWeight: 600, marginTop: 2 }}>{overrideLabel(v)}{v.override_note && v.override_note !== 'No note given' ? <span style={{ fontWeight: 400, color: '#3A4152' }}> · “{v.override_note}”</span> : null}</div>}
            </li>
          ))}
          {!versions.length && <li style={{ fontSize: 13, color: 'var(--muted)' }}>Pick an SOP to see its versions.</li>}
        </ul>
      </div>
      {anyway && <PublishAnyway tests={anyway.tests} version={anyway.version} busy={false} onCancel={() => setAnyway(null)}
        onPublish={(note) => { sock.current?.send({ type: 'publish', area: anyway.area, version: anyway.version, override: true, note: note.trim() || 'No note given' }); setAnyway(null) }} />}
    </section>
  )
}

/** Why /ws/sop closed, in words: the server's reason, else its last error, else what the close code means. */
function closeText(code: number, reason: string, lastError: string): string {
  const known: Record<number, string> = {
    1000: 'the server ended the session', 1001: 'the server is restarting', 1006: 'could not reach the server (network or server down)',
    1011: 'the server hit an error', 1013: 'the server is busy, try again in a moment', [WS_DAILY_LIMIT]: "today's demo limit is reached",
  }
  const why = reason && reason !== 'access_code' ? reason : lastError || known[code] || 'the connection closed'
  return `${why} (code ${code})`
}

function errorText(code: string, message: string): string {
  if (code === 'tests_required') return 'Tests first: run the tests on this draft and get a pass, then publish.'
  if (code === 'needs_manager') return 'A manager has to publish this. Ask your manager, or switch the role if you are one.'
  return message
}

function StatusTag({ s }: { s: string }) {
  const [c, bg] = s === 'live' ? ['var(--green)', 'var(--tint-green)'] : s === 'draft' ? ['var(--saffron-ink-2)', 'var(--tint-saffron)'] : ['var(--muted)', 'var(--tint-grey)']
  return <span style={{ fontSize: 11, fontWeight: 600, color: c, background: bg, borderRadius: 999, padding: '1px 7px' }}>{s === 'retired' ? 'old' : s}</span>
}

function EntryView({ e, last, onOption }: { e: Entry; last: boolean; onOption: (t: string) => void }) {
  const bubble: CSSProperties = { maxWidth: '90%', borderRadius: 14, padding: '10px 12px', fontSize: 14, lineHeight: 1.45 }
  switch (e.k) {
    case 'me':
      return <div style={{ ...bubble, alignSelf: 'flex-end', background: 'var(--navy)', color: '#fff', borderBottomRightRadius: 4 }}>{e.voice && <span style={{ fontSize: 12, color: 'var(--on-navy)' }}>You said: </span>}{e.text}</div>
    case 'reply':
      return (
        <div style={{ alignSelf: 'flex-start', maxWidth: '92%' }}>
          <div style={{ ...bubble, maxWidth: 'none', background: e.kind === 'clarify' ? 'var(--tint-saffron)' : 'var(--tint-grey)', borderBottomLeftRadius: 4 }}>
            {e.kind === 'clarify' && <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--saffron-ink-2)', marginBottom: 2 }}>Question</div>}
            {e.text}
          </div>
          {last && e.options && (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 6 }}>
              {e.options.map((o) => <button key={o} type="button" onClick={() => onOption(o)} style={{ minHeight: 36, padding: '0 12px', borderRadius: 999, border: '1px solid var(--navy)', background: '#fff', color: 'var(--navy)', font: "600 13px 'Inter', sans-serif" }}>{o}</button>)}
            </div>
          )}
        </div>
      )
    case 'draft':
      return <DiffCard diff={e.diff} conflicts={e.conflicts} />
    case 'test': {
      const passed = e.results.filter((r) => r.pass).length
      const on = e.version ? `Draft v${e.version}` : 'the live SOP'
      const [c, bg, head] = e.you ? (
        e.status === 'running' ? ['var(--navy)', 'var(--tint-navy)', `Your test call as ${e.you} on ${on}: scored when you hang up…`]
          : e.status === 'passed' ? ['var(--green)', 'var(--tint-green)', `Your test call as ${e.you} passed on ${on}`]
          : ['var(--red-2)', '#FBEDEC', `Your test call as ${e.you} failed on ${on}`]
      ) : e.status === 'running' ? ['var(--navy)', 'var(--tint-navy)', `Testing Draft v${e.version}… ${e.results.length} done`]
        : e.status === 'passed' ? ['var(--green)', 'var(--tint-green)', `${passed} of ${e.results.length} passed on Draft v${e.version}`]
        : ['var(--red-2)', '#FBEDEC', `${passed} of ${e.results.length} passed. Not ready to publish`]
      return (
        <div style={{ border: `1px solid ${c}`, borderRadius: 12, padding: 12, background: '#fff' }}>
          <div style={{ fontSize: 13, fontWeight: 700, color: c, background: bg, borderRadius: 8, padding: '6px 10px' }}>{head}</div>
          <ul style={{ listStyle: 'none', margin: '8px 0 0', padding: 0, display: 'flex', flexDirection: 'column', gap: 4 }}>
            {e.results.map((r) => (
              <li key={r.persona_id} style={{ fontSize: 13, display: 'flex', gap: 8 }}>
                <span aria-label={r.pass ? 'passed' : 'failed'} style={{ color: r.pass ? 'var(--green)' : 'var(--red-2)', fontWeight: 700 }}>{r.pass ? '✓' : '!'}</span>
                <span><strong style={{ fontWeight: 600 }}>{r.name}</strong>{r.note && <span style={{ color: 'var(--muted)' }}> · {r.note}</span>}</span>
              </li>
            ))}
          </ul>
          <Link to={`/testlab?run=${e.run_id}`} style={{ display: 'inline-block', fontSize: 12, marginTop: 8 }}>Open in Test Call Lab</Link>
        </div>
      )
    }
    case 'published':
      return (
        <div style={{ fontSize: 14, fontWeight: 600, color: e.label ? 'var(--saffron-ink-2)' : 'var(--green)', background: e.label ? 'var(--tint-saffron)' : 'var(--tint-green)', borderRadius: 12, padding: 12 }}>
          Live v{e.version}{e.label ? ` · ${e.label}` : ''}. {e.note ?? 'Saathi uses this from the next call'}.
          {e.overrideNote && e.overrideNote !== 'No note given' && <div style={{ fontWeight: 400, marginTop: 4 }}>Note: “{e.overrideNote}”</div>}
        </div>
      )
    case 'rolled_back':
      return <div style={{ fontSize: 14, fontWeight: 600, color: 'var(--navy)', background: 'var(--tint-navy)', borderRadius: 12, padding: 12 }}>Rolled back. Live v{e.live_version}; v{e.discarded_version} is not used.</div>
    case 'error':
      return <div role="alert" style={{ fontSize: 14, color: 'var(--red-2)', background: '#FBEDEC', borderRadius: 12, padding: 12 }}>{e.message}</div>
  }
}

export function DiffCard({ diff, conflicts }: { diff: SopDiff; conflicts: Conflict[] }) {
  return (
    <div style={{ border: '2px solid var(--saffron-ink)', borderRadius: 12, padding: 12, background: '#fff', display: 'flex', flexDirection: 'column', gap: 8 }}>
      <div style={{ fontSize: 14, fontWeight: 700 }}>{diff.from_version == null ? `New SOP · Draft v${diff.to_version}` : `Live v${diff.from_version} → Draft v${diff.to_version}`}</div>
      <ol style={{ listStyle: 'none', margin: 0, padding: 0, display: 'flex', flexDirection: 'column', gap: 4 }}>
        {diff.steps.map((s, i) => <StepDiff key={i} s={s} />)}
      </ol>
      {diff.fields.map((f) => <FieldDiff key={f.field} f={f} />)}
      {conflicts.map((c, i) => (
        <div key={i} style={{ fontSize: 13, borderRadius: 8, padding: '6px 10px', color: c.blocking ? 'var(--red-2)' : 'var(--saffron-ink-2)', background: c.blocking ? '#FBEDEC' : 'var(--tint-saffron)' }}>
          <strong>{c.blocking ? 'Blocks publish: ' : 'Note: '}</strong>{c.message}
        </div>
      ))}
    </div>
  )
}

function StepDiff({ s }: { s: SopDiff['steps'][number] }) {
  const base: CSSProperties = { fontSize: 13, borderRadius: 8, padding: '5px 8px', lineHeight: 1.4 }
  if (s.op === 'same') return <li style={{ ...base, color: 'var(--muted)' }}>{s.text}</li>
  if (s.op === 'removed') return <li style={{ ...base, background: '#FBEDEC', color: '#7A1F1A', textDecoration: 'line-through' }}><span className="sr">Removed: </span>{s.text}</li>
  if (s.op === 'added') return <li style={{ ...base, background: 'var(--tint-green)', color: '#14532F' }}><strong aria-hidden="true">+ </strong><span className="sr">Added: </span>{s.text}</li>
  return (
    <li style={{ ...base, background: 'var(--tint-green)', color: '#14532F' }}>
      {s.old_text && <div style={{ textDecoration: 'line-through', color: '#7A1F1A' }}><span className="sr">Was: </span>{s.old_text}</div>}
      <span className="sr">Now: </span>{s.text}
    </li>
  )
}

function FieldDiff({ f }: { f: SopDiff['fields'][number] }) {
  const label = FIELD_LABEL[f.field] ?? f.field
  if (Array.isArray(f.after)) {
    const before = (Array.isArray(f.before) ? f.before : []) as string[]
    const after = f.after as string[]
    const add = after.filter((x) => !before.includes(x)), rem = before.filter((x) => !after.includes(x))
    return (
      <div style={{ fontSize: 13 }}>
        <strong>{label}:</strong>{' '}
        {add.map((x) => <span key={x} style={{ fontFamily: 'ui-monospace, monospace', fontSize: 12, background: 'var(--tint-green)', color: '#14532F', borderRadius: 6, padding: '2px 6px', marginRight: 4 }}>+ {x}</span>)}
        {rem.map((x) => <span key={x} style={{ fontFamily: 'ui-monospace, monospace', fontSize: 12, background: '#FBEDEC', color: '#7A1F1A', borderRadius: 6, padding: '2px 6px', marginRight: 4, textDecoration: 'line-through' }}>{x}</span>)}
      </div>
    )
  }
  return (
    <div style={{ fontSize: 13 }}>
      <strong>{label}:</strong>{' '}
      {f.before != null && <span style={{ textDecoration: 'line-through', color: '#7A1F1A' }}>{String(f.before)}</span>}{' '}
      <span style={{ color: '#14532F' }}>{String(f.after)}</span>
    </div>
  )
}

function MicIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
      <rect x="9" y="3" width="6" height="11" rx="3" fill="currentColor" stroke="none" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
    </svg>
  )
}
