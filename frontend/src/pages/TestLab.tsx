// Test Call Lab. Ports design/mockups/TestLab.dc.html.
// GET /api/testlab/personas, POST /api/testlab/run, poll GET /api/testlab/runs/{run_id} (docs/API.md).
// ?run=<run_id> opens a run started elsewhere (e.g. an SOP draft test from the SOPs page).
import { useEffect, useState, type CSSProperties } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { LANG_LABEL } from '../lib/console'
import { mockable, USE_MOCKS } from '../lib/mock'
import { MOCK_PERSONAS, mockGetRun, mockStartRun } from '../mocks/testlab'

export type Persona = { id: string; name: string; lang: string; scenario: string }
export type Check = { label: string; ok: boolean; note?: string }
export type RunResult = { persona_id: string; pass: boolean; checks: Check[]; median_latency_ms?: number | null; name?: string }
export type TestRun = { status: 'queued' | 'running' | 'done' | 'passed' | 'failed' | 'error'; results: RunResult[] }

const LAST_RUN = 'saathi.testlab.last_run'
const btn: CSSProperties = { minHeight: 44, padding: '0 18px', borderRadius: 10, font: "600 14px 'Inter', sans-serif" }
/** Last run from this browser; mock run ids are ignored once mocks are off. */
function storedRun(): string | null {
  const id = localStorage.getItem(LAST_RUN)
  if (USE_MOCKS) return id ?? 'mock_seed'
  return id?.startsWith('mock_') ? null : id
}
const running = (r: TestRun | null) => !!r && (r.status === 'running' || r.status === 'queued')

export default function TestLab() {
  const [params, setParams] = useSearchParams()
  const [personas, setPersonas] = useState<Persona[] | null>(null)
  const [runId, setRunId] = useState<string | null>(() => params.get('run') ?? storedRun())
  const [run, setRun] = useState<TestRun | null>(null)
  const [sel, setSel] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)

  useEffect(() => {
    mockable<Persona[]>('/api/testlab/personas', () => MOCK_PERSONAS.map(({ result: _r, ...p }) => p))
      .then(setPersonas)
      .catch((e: Error) => setErr(`Could not load personas: ${e.message}`))
  }, [])

  // Poll the open run until it finishes.
  useEffect(() => {
    if (!runId) return
    let alive = true
    let timer: ReturnType<typeof setTimeout>
    const tick = async () => {
      try {
        const r = await mockable<TestRun>(`/api/testlab/runs/${runId}`, () => mockGetRun(runId))
        if (!alive) return
        setRun(r)
        if (running(r)) timer = setTimeout(tick, 1000)
      } catch (e) {
        if (alive) setErr(`Could not load the test run: ${(e as Error).message}`)
      }
    }
    void tick()
    return () => { alive = false; clearTimeout(timer) }
  }, [runId])

  async function start(ids: string[]) {
    setErr(null)
    try {
      const { run_id } = await mockable<{ run_id: string }>('/api/testlab/run', () => mockStartRun(ids), { method: 'POST', body: JSON.stringify({ persona_ids: ids }) })
      localStorage.setItem(LAST_RUN, run_id)
      setRun({ status: 'running', results: [] })
      setRunId(run_id)
      if (params.get('run')) setParams({})
    } catch (e) {
      setErr(`Could not start the test: ${(e as Error).message}`)
    }
  }

  const byId = new Map(run?.results.map((r) => [r.persona_id, r]) ?? [])
  // Personas from the run that the list endpoint doesn't know (e.g. SOP-specific ones) still show up.
  const list: Persona[] = [...(personas ?? [])]
  for (const r of run?.results ?? []) if (!list.some((p) => p.id === r.persona_id)) list.push({ id: r.persona_id, name: r.name ?? r.persona_id, lang: '', scenario: '' })
  const selId = sel ?? run?.results.find((r) => !r.pass)?.persona_id ?? list[0]?.id
  const selected = list.find((p) => p.id === selId)
  const result = selId ? byId.get(selId) : undefined
  const passed = run?.results.filter((r) => r.pass).length ?? 0
  const total = run?.results.length ?? 0
  const failed = total - passed

  return (
    <main style={{ maxWidth: 1200, margin: '0 auto', padding: '28px 24px', display: 'flex', flexDirection: 'column', gap: 20 }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'flex-end', gap: 12 }}>
        <div>
          <h1 style={{ margin: 0, fontFamily: 'var(--font-head)', fontSize: 28 }}>Test before going live</h1>
          <p style={{ margin: '6px 0 0', fontSize: 15, color: 'var(--muted)' }}>AI customers call Saathi in a sandbox. Nothing real happens to orders or payments.</p>
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center' }}>
          {USE_MOCKS && <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--saffron-ink-2)', background: 'var(--tint-saffron)', borderRadius: 999, padding: '5px 12px' }}>Sample data</span>}
          <Summary run={run} passed={passed} failed={failed} total={total} />
        </div>
      </div>
      {err && <div role="alert" style={{ fontSize: 14, color: 'var(--red-2)' }}>{err}</div>}

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 20, alignItems: 'flex-start' }}>
        <section aria-label="Test personas" style={{ flex: '1 1 300px', minWidth: 0, display: 'flex', flexDirection: 'column', gap: 10 }}>
          <button type="button" disabled={!personas || running(run)} onClick={() => start(list.map((p) => p.id))}
            style={{ ...btn, border: 0, background: 'var(--navy)', color: '#fff' }}>{running(run) ? `Calling… ${total} of ${list.length}` : `Run all ${list.length || ''} test calls`}</button>
          {!personas && !err && <div style={{ fontSize: 13, color: 'var(--muted)' }}>Loading personas…</div>}
          {list.map((p) => {
            const r = byId.get(p.id)
            const on = p.id === selId
            const [label, color] = r ? (r.pass ? ['Pass', 'var(--green)'] : ['Fail', 'var(--red-2)']) : running(run) ? ['Calling…', 'var(--muted)'] : ['Not run', 'var(--muted)']
            return (
              <button key={p.id} type="button" onClick={() => setSel(p.id)} aria-pressed={on} style={{
                textAlign: 'left', minHeight: 64, borderRadius: 12, padding: on ? '11px 13px' : '12px 14px', background: '#fff', font: 'inherit', color: 'var(--ink)',
                border: on ? '2px solid var(--navy)' : '1px solid var(--line)',
              }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, alignItems: 'center' }}>
                  <strong style={{ fontSize: 14 }}>{p.name}</strong><span style={{ fontSize: 12, fontWeight: 700, color }}>{label}</span>
                </div>
                <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 4 }}>{p.scenario}</div>
              </button>
            )
          })}
          <button type="button" disabled title="Personas are defined in testlab/ for the prototype"
            style={{ ...btn, border: '1px dashed #9AA1B2', borderRadius: 12, background: 'transparent', color: 'var(--navy)' }}>+ New persona</button>
        </section>

        <section aria-label="Scorecard" style={{ flex: '999 1 520px', minWidth: 0, background: '#fff', border: '1px solid var(--line)', borderRadius: 16, padding: 20, display: 'flex', flexDirection: 'column', gap: 14 }}>
          <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', gap: 10, alignItems: 'baseline' }}>
            <h2 style={{ margin: 0, fontSize: 18 }}>{selected?.name ?? 'Pick a persona'}</h2>
            {result?.median_latency_ms != null && <span style={{ fontSize: 13, color: 'var(--muted)' }}>Median latency {result.median_latency_ms} ms</span>}
            {!result && selected?.lang && <span style={{ fontSize: 13, color: 'var(--muted)' }}>{LANG_LABEL[selected.lang] ?? selected.lang}</span>}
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
            {!result && (
              <p style={{ margin: 0, fontSize: 14, color: 'var(--muted)' }}>
                {running(run) ? 'This test call is still running. Gemini Flash scores it as soon as it ends.' : 'Not tested yet. Run the test calls to see the scorecard.'}
                {selected?.scenario ? ` Scenario: ${selected.scenario}.` : ''}
              </p>
            )}
          </div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>
            <button type="button" disabled={!selected || running(run)} onClick={() => selected && start([selected.id])} style={{ ...btn, border: 0, background: 'var(--navy)', color: '#fff' }}>Run this test again</button>
            <button type="button" disabled title="Call recordings arrive with the Test Call Lab runner" style={{ ...btn, border: '1px solid var(--navy)', background: '#fff', color: 'var(--navy)' }}>Listen to the call</button>
            <Link to="/settings" style={{ display: 'inline-flex', alignItems: 'center', minHeight: 44, padding: '0 18px', border: '1px solid var(--navy)', borderRadius: 10, color: 'var(--navy)', fontWeight: 600, fontSize: 14, textDecoration: 'none' }}>Open settings</Link>
          </div>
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
