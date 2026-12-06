// Test Call Lab. Ports design/mockups/TestLab.dc.html.
// LIVE data (no mocks): GET /api/testlab/personas, POST /api/testlab/run (engine text | voice, toggle), poll GET /api/testlab/runs/{run_id}.
// ?run=<run_id> opens a run started elsewhere (e.g. an SOP draft test from the SOPs page).
import { useEffect, useState, type CSSProperties } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { LANG_LABEL } from '../lib/console'
import { LISTEN_LABEL, LISTEN_NOTE, useListen } from '../lib/listen'
import { useSandboxRuns } from '../lib/sandbox'
import CallYourself from '../components/CallYourself'
import { getName } from '../lib/sop'
import { api } from '../lib/ws'

export type Persona = { id: string; name: string; lang: string; scenario: string; detail?: string; sops?: string[]; custom?: boolean }
export type Check = { label: string; ok: boolean; note?: string; by?: 'code' | 'gemini' }
export type RunResult = {
  persona_id: string; name?: string; detail?: string; scenario?: string
  status?: 'queued' | 'running' | 'passed' | 'failed' | 'error'
  pass: boolean | null                          // null until this persona is scored
  checks: Check[]; error?: string
  median_latency_ms?: number | null             // voice engine only
  latency_median_ms?: number | null             // runs stored before the field was renamed (c210059)
  call_id?: string                              // once the test call starts; voice runs: /ws/listen/{call_id} while running
}
export type TestRun = { run_id?: string; engine?: 'text' | 'voice'; status: 'queued' | 'running' | 'done' | 'passed' | 'failed' | 'error'; results: RunResult[] }

const LAST_RUN = 'saathi.testlab.last_run'
const btn: CSSProperties = { minHeight: 44, padding: '0 18px', borderRadius: 10, font: "600 14px 'Inter', sans-serif" }
/** Last run from this browser (ids from the old sample data are ignored). */
function storedRun(): string | null {
  const id = localStorage.getItem(LAST_RUN)
  return id?.startsWith('mock_') ? null : id
}
type Engine = 'text' | 'voice'
const ENGINE_KEY = 'saathi.testlab_engine'
const VOICE_INR = 25  // rough Gemini Live cost of one voice test call (both sides), shown before running

/** "Text (cheap) | Voice (~₹25 per test)": which engine plays the AI customer. Remembered per browser. */
function EngineToggle({ engine, onChange, disabled }: { engine: Engine; onChange: (e: Engine) => void; disabled?: boolean }) {
  const opt = (e: Engine, label: string) => (
    <button type="button" aria-pressed={engine === e} disabled={disabled} onClick={() => onChange(e)}
      style={{ flex: 1, minHeight: 40, border: 0, padding: '0 6px', whiteSpace: 'nowrap', font: "600 12.5px 'Inter', sans-serif", cursor: disabled ? 'default' : 'pointer',
        background: engine === e ? 'var(--navy)' : '#fff', color: engine === e ? '#fff' : 'var(--navy)' }}>{label}</button>
  )
  return (
    <div role="group" aria-label="Test call engine" style={{ display: 'flex', border: '1px solid var(--navy)', borderRadius: 10, overflow: 'hidden' }}>
      {opt('text', 'Text (cheap)')}{opt('voice', `Voice (~₹${VOICE_INR} per test)`)}
    </div>
  )
}

const running = (r: TestRun | null) => !!r && (r.status === 'running' || r.status === 'queued')
const scored = (r?: RunResult) => !!r && r.pass !== null && r.pass !== undefined

export default function TestLab() {
  const [params, setParams] = useSearchParams()
  const [personas, setPersonas] = useState<Persona[] | null>(null)
  const [runId, setRunId] = useState<string | null>(() => params.get('run') ?? storedRun())
  const [run, setRun] = useState<TestRun | null>(null)
  const [sel, setSel] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)
  const [deleted, setDeleted] = useState<string[]>([])
  const [engine, setEngineState] = useState<Engine>(() => (localStorage.getItem(ENGINE_KEY) === 'voice' ? 'voice' : 'text'))
  const setEngine = (e: Engine) => { setEngineState(e); localStorage.setItem(ENGINE_KEY, e) }

  useEffect(() => {
    api<Persona[]>('/api/testlab/personas')
      .then(setPersonas)
      .catch((e: Error) => setErr(`Could not load personas: ${e.message}`))
    // Nothing run from this browser yet: open the latest run, if any.
    if (!new URLSearchParams(window.location.search).get('run') && !storedRun()) api<TestRun[]>('/api/testlab/runs?limit=1').then((rs) => { if (rs[0]?.run_id) setRunId((cur) => cur ?? rs[0].run_id!) }).catch(() => {})
  }, [])

  // A sandbox call ("Call Saathi yourself") started in another tab: open its run, so its scorecard shows here.
  useSandboxRuns((r) => { setErr(null); setSel('you'); setRun(null); setRunId(r.run_id); if (params.get('run')) setParams({}) })

  // Poll the open run until it finishes.
  useEffect(() => {
    if (!runId) return
    let alive = true
    let timer: ReturnType<typeof setTimeout>
    const tick = async () => {
      try {
        const r = await api<TestRun>(`/api/testlab/runs/${runId}`)
        if (!alive) return
        setRun(r)
        if (running(r)) timer = setTimeout(tick, 2000)
      } catch (e) {
        if (alive) setErr(`Could not load the test run: ${(e as Error).message}`)
      }
    }
    void tick()
    return () => { alive = false; clearTimeout(timer) }
  }, [runId])

  async function start(ids: string[]) {
    setErr(null)
    if (engine === 'voice' && ids.length > 1 && !window.confirm(`Run ${ids.length} voice test calls? About ₹${ids.length * VOICE_INR} in Gemini cost, and a few minutes each.`)) return
    try {
      const { run_id } = await api<{ run_id: string }>('/api/testlab/run', { method: 'POST', body: JSON.stringify({ persona_ids: ids, mode: engine }) })
      localStorage.setItem(LAST_RUN, run_id)
      setRun({ status: 'running', engine, results: [] })
      setRunId(run_id)
      if (params.get('run')) setParams({})
    } catch (e) {
      setErr(`Could not start the test: ${(e as Error).message}`)
    }
  }

  async function removePersona(p: Persona) {
    if (!window.confirm(`Delete the test persona “${p.name}”?`)) return
    setErr(null)
    try {
      await api(`/api/testlab/personas/${encodeURIComponent(p.id)}`, { method: 'DELETE' })
      setPersonas((ps) => ps?.filter((x) => x.id !== p.id) ?? null)
      setDeleted((d) => [...d, p.id])
      setSel(null)
    } catch (e) {
      setErr(`Could not delete the persona: ${(e as Error).message}`)
    }
  }

  const byId = new Map(run?.results.map((r) => [r.persona_id, r]) ?? [])
  // Personas from the run that the list endpoint doesn't know (e.g. SOP-specific ones) still show up.
  const list: Persona[] = [...(personas ?? [])]
  for (const r of run?.results ?? []) if (!deleted.includes(r.persona_id) && !list.some((p) => p.id === r.persona_id)) list.push({ id: r.persona_id, name: r.name ?? r.persona_id, lang: '', scenario: '' })
  const selId = sel ?? run?.results.find((r) => !r.pass && list.some((p) => p.id === r.persona_id))?.persona_id ?? list[0]?.id
  const selected = list.find((p) => p.id === selId)
  const result = selId ? byId.get(selId) : undefined
  const done = run?.results.filter(scored) ?? []
  const passed = done.filter((r) => r.pass).length
  const failed = done.length - passed
  const total = run?.results.length ?? 0
  // Only voice runs have audio; text runs also carry a call_id but nothing to hear. Listen follows the selected
  // persona while it is calling, else whichever persona of the voice run is calling now.
  const calling = run?.engine === 'voice' ? (result?.status === 'running' ? result : run.results.find((r) => r.status === 'running' && r.call_id)) : undefined
  const listenId = calling?.call_id
  const callingName = calling && calling !== result ? (list.find((p) => p.id === calling.persona_id)?.name ?? calling.name ?? calling.persona_id) : null
  const listen = useListen(listenId)
  const latency = result?.median_latency_ms ?? result?.latency_median_ms
  const scenarioText = selected?.detail ?? selected?.scenario

  return (
    <main style={{ maxWidth: 1200, margin: '0 auto', padding: '28px 24px', display: 'flex', flexDirection: 'column', gap: 20 }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'flex-end', gap: 12 }}>
        <div>
          <h1 style={{ margin: 0, fontFamily: 'var(--font-head)', fontSize: 28 }}>Test before going live</h1>
          <p style={{ margin: '6px 0 0', fontSize: 15, color: 'var(--muted)' }}>AI customers call Saathi in a sandbox. Nothing real happens to orders or payments.</p>
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center' }}>
          <Summary run={run} passed={passed} failed={failed} total={total} />
        </div>
      </div>
      {err && <div role="alert" style={{ fontSize: 14, color: 'var(--red-2)' }}>{err}</div>}

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 20, alignItems: 'flex-start' }}>
        <section aria-label="Test personas" style={{ flex: '1 1 300px', minWidth: 0, display: 'flex', flexDirection: 'column', gap: 10 }}>
          <EngineToggle engine={engine} onChange={setEngine} disabled={running(run)} />
          <button type="button" disabled={!personas || running(run)} onClick={() => start(list.map((p) => p.id))}
            style={{ ...btn, border: 0, background: 'var(--navy)', color: '#fff' }}>{running(run) ? `Calling… ${done.length} of ${total} done` : `Run all ${list.length || ''} test calls`}</button>
          <CallYourself label="Call Saathi yourself" note="Uses the live SOPs." style={{ ...btn, width: '100%', border: '1px solid var(--navy)', background: '#fff', color: 'var(--navy)' }} />
          {!personas && !err && <div style={{ fontSize: 13, color: 'var(--muted)' }}>Loading personas…</div>}
          {list.map((p) => {
            const r = byId.get(p.id)
            const on = p.id === selId
            const [label, color] = scored(r) ? (r!.status === 'error' ? ['Error', 'var(--red-2)'] : r!.pass ? ['Pass', 'var(--green)'] : ['Fail', 'var(--red-2)'])
              : r?.status === 'running' ? ['Calling…', 'var(--navy)'] : r && running(run) ? ['Waiting', 'var(--muted)'] : ['Not run', 'var(--muted)']
            return (
              <button key={p.id} type="button" onClick={() => setSel(p.id)} aria-pressed={on} style={{
                textAlign: 'left', minHeight: 64, borderRadius: 12, padding: on ? '11px 13px' : '12px 14px', background: '#fff', font: 'inherit', color: 'var(--ink)',
                border: on ? '2px solid var(--navy)' : '1px solid var(--line)',
              }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, alignItems: 'center' }}>
                  <strong style={{ fontSize: 14 }}>{p.name}</strong><span style={{ fontSize: 12, fontWeight: 700, color, whiteSpace: 'nowrap' }}>{label}</span>
                </div>
                <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 4 }}>{p.detail ?? p.scenario}</div>
              </button>
            )
          })}
          {adding ? (
            <NewPersona onCancel={() => setAdding(false)} onCreated={(np) => { setPersonas((ps) => [...(ps ?? []), np]); setSel(np.id); setAdding(false) }} />
          ) : (
            <button type="button" onClick={() => setAdding(true)} disabled={!personas}
              style={{ ...btn, border: '1px dashed #9AA1B2', borderRadius: 12, background: 'transparent', color: 'var(--navy)' }}>+ New persona</button>
          )}
        </section>

        <section aria-label="Scorecard" style={{ flex: '999 1 520px', minWidth: 0, background: '#fff', border: '1px solid var(--line)', borderRadius: 16, padding: 20, display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', gap: 10, alignItems: 'baseline' }}>
            <h2 style={{ margin: 0, fontSize: 18 }}>{selected?.name ?? 'Pick a persona'}</h2>
            {latency != null && <span style={{ fontSize: 13, color: 'var(--muted)' }}>Median latency {latency} ms</span>}
            {latency == null && selected?.lang && <span style={{ fontSize: 13, color: 'var(--muted)' }}>{LANG_LABEL[selected.lang] ?? selected.lang}</span>}
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            {result?.checks.map((c, i) => (
              <div key={i} style={{ display: 'flex', gap: 12, alignItems: 'flex-start', padding: '10px 12px', borderRadius: 10, background: c.ok ? '#F1F8F4' : '#FBEDEC' }}>
                <span aria-hidden="true" style={{ flexShrink: 0, width: 22, height: 22, borderRadius: '50%', background: c.ok ? 'var(--green)' : 'var(--red-2)', color: '#fff', fontSize: 13, fontWeight: 700, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>{c.ok ? '✓' : '!'}</span>
                <div>
                  <div style={{ fontSize: 14, fontWeight: 600 }}><span style={{ position: 'absolute', width: 1, height: 1, overflow: 'hidden', clip: 'rect(0 0 0 0)' }}>{c.ok ? 'Passed: ' : 'Failed: '}</span>{c.label}</div>
                  {c.note && <div style={{ fontSize: 13, color: '#3A4152' }}>{c.note}</div>}
                </div>
              </div>
            ))}
            {result?.error && <div role="alert" style={{ fontSize: 13, color: 'var(--red-2)' }}>The test call stopped with an error: {result.error}</div>}
            {!scored(result) && (
              <p style={{ margin: 0, fontSize: 14, color: 'var(--muted)' }}>
                {result?.status === 'running' ? 'This test call is running now. Gemini Flash scores it as soon as it ends.'
                  : result && running(run) ? 'Waiting for its turn. Gemini Flash scores each call as soon as it ends.'
                  : 'Not tested yet. Run the test calls to see the scorecard.'}
                {scenarioText ? ` Scenario: ${scenarioText.replace(/\.$/, '')}.` : ''}
              </p>
            )}
          </div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
            {selected?.id === 'you'
              ? <CallYourself label="Call again" note="Uses the live SOPs." style={{ ...btn, border: 0, background: 'var(--navy)', color: '#fff' }} />
              : <button type="button" disabled={!selected || running(run)} onClick={() => selected && start([selected.id])} style={{ ...btn, border: 0, background: 'var(--navy)', color: '#fff' }}>Run this test again</button>}
            <button type="button" onClick={listen.toggle} disabled={!listenId || listen.status === 'connecting'} aria-pressed={listen.status === 'on'}
              title={listenId ? (callingName ? `Hear ${callingName}'s test call live` : 'Hear this test call live') : run?.engine === 'voice' ? 'You can listen while a voice test call is running' : 'Text test calls have no audio: switch to Voice'}
              style={{ ...btn, border: '1px solid var(--navy)', background: listen.status === 'on' ? 'var(--navy)' : '#fff', color: listen.status === 'on' ? '#fff' : 'var(--navy)' }}>
              {listen.status === 'off' || listen.status === 'ended' || listen.status === 'error' || listen.status === 'needs_code' ? (callingName ? `Listen to ${callingName}` : 'Listen to the call') : LISTEN_LABEL[listen.status]}</button>
            <Link to="/settings" style={{ display: 'inline-flex', alignItems: 'center', minHeight: 44, padding: '0 18px', border: '1px solid var(--navy)', borderRadius: 10, color: 'var(--navy)', fontWeight: 600, fontSize: 14, textDecoration: 'none' }}>Open settings</Link>
            {selected?.custom && (
              <button type="button" disabled={running(run)} onClick={() => void removePersona(selected)}
                style={{ ...btn, border: '1px solid var(--red-2)', background: '#fff', color: 'var(--red-2)' }}>Delete persona</button>
            )}
          </div>
          {listenId && LISTEN_NOTE[listen.status] && <div role="status" style={{ fontSize: 12, color: 'var(--muted)' }}>{LISTEN_NOTE[listen.status]}</div>}
        </section>
      </div>
    </main>
  )
}

function Summary({ run, passed, failed, total }: { run: TestRun | null; passed: number; failed: number; total: number }) {
  if (!run) return <div style={{ background: '#fff', border: '1px solid var(--line)', borderRadius: 12, padding: '10px 14px', fontSize: 14, color: 'var(--muted)' }}>No test run yet.</div>
  if (running(run)) return <div role="status" style={{ background: 'var(--tint-navy)', border: '1px solid #C3CADB', borderRadius: 12, padding: '10px 14px', fontSize: 14 }}><strong style={{ color: 'var(--navy)' }}>Testing…</strong> {passed} passed, {failed} failed so far.</div>
  const ok = failed === 0 && total > 0
  return (
    <div role="status" style={{ background: ok ? 'var(--tint-green)' : 'var(--tint-saffron)', border: `1px solid ${ok ? '#A9D3BA' : '#E8B98E'}`, borderRadius: 12, padding: '10px 14px', fontSize: 14 }}>
      <strong style={{ color: ok ? 'var(--green)' : 'var(--saffron-ink-2)' }}>{passed} of {total} passed.</strong>{' '}
      {ok ? 'Ready to publish.' : `Fix ${failed} failure${failed > 1 ? 's' : ''} before publishing.`}
    </div>
  )
}

const LANGS: [string, string][] = [['hinglish', 'Hinglish'], ['hindi', 'Hindi'], ['tamil-english', 'Tamil-English'], ['tamil', 'Tamil'], ['telugu', 'Telugu'], ['marathi', 'Marathi'], ['bengali', 'Bengali'], ['english', 'English']]
const field: CSSProperties = { width: '100%', minHeight: 40, border: '1px solid #C3CADB', borderRadius: 10, padding: '0 10px', font: "14px 'Inter', sans-serif", color: 'var(--ink)', background: '#fff', boxSizing: 'border-box' }
const flabel: CSSProperties = { display: 'block', fontSize: 12, fontWeight: 600, color: 'var(--muted)', margin: '10px 0 4px' }

/** "+ New persona": POST /api/testlab/personas. The backend picks a seeded customer who speaks the language. */
function NewPersona({ onCreated, onCancel }: { onCreated: (p: Persona) => void; onCancel: () => void }) {
  const [name, setName] = useState('')
  const [lang, setLang] = useState('hinglish')
  const [scenario, setScenario] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  async function save(e: React.FormEvent) {
    e.preventDefault()
    if (!name.trim() || !scenario.trim()) { setErr('Add a name and what the caller wants.'); return }
    setBusy(true); setErr(null)
    try {
      onCreated(await api<Persona>('/api/testlab/personas', { method: 'POST', body: JSON.stringify({ name: name.trim(), lang, scenario: scenario.trim(), detail: scenario.trim().split(/(?<=[.!?])\s/)[0].slice(0, 80), by: getName() }) }))
    } catch (e2) {
      setErr(`Could not save: ${(e2 as Error).message}`)
      setBusy(false)
    }
  }

  return (
    <form onSubmit={save} aria-label="New test persona" style={{ background: '#fff', border: '1px solid var(--line)', borderRadius: 12, padding: 14 }}>
      <strong style={{ fontSize: 14 }}>New test persona</strong>
      <label htmlFor="np-name" style={flabel}>Name</label>
      <input id="np-name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Late delivery, Hindi" style={field} autoFocus />
      <label htmlFor="np-lang" style={flabel}>Language</label>
      <select id="np-lang" value={lang} onChange={(e) => setLang(e.target.value)} style={field}>
        {LANGS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
      <label htmlFor="np-scenario" style={flabel}>What the caller wants and how they behave</label>
      <textarea id="np-scenario" value={scenario} onChange={(e) => setScenario(e.target.value)} rows={4}
        placeholder="e.g. Order is 5 days late. Polite at first, gets impatient if asked to wait again. Wants a refund."
        style={{ ...field, padding: 10, minHeight: 90, resize: 'vertical' }} />
      {err && <div role="alert" style={{ fontSize: 13, color: 'var(--red-2)', marginTop: 8 }}>{err}</div>}
      <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
        <button type="submit" disabled={busy} style={{ ...btn, border: 0, background: 'var(--navy)', color: '#fff' }}>{busy ? 'Saving…' : 'Save persona'}</button>
        <button type="button" onClick={onCancel} style={{ ...btn, border: '1px solid #C3CADB', background: '#fff', color: 'var(--navy)' }}>Cancel</button>
      </div>
    </form>
  )
}
