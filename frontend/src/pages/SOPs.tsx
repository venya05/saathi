// Train Saathi / SOPs page. Ports design/mockups/SOPs.dc.html + the Train Saathi chat panel (UI_SPEC screen 8).
// REST + /ws/sop from docs/API.md (FR8). ?area=<slug> opens one SOP.
import { useCallback, useEffect, useRef, useState, type CSSProperties } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import PublishAnyway from '../components/PublishAnyway'
import TrainSaathi from '../components/TrainSaathi'
import {
  ALL_TOOLS, GROUPS, overrideLabel, type TestsState, addGlossary, createSop, deleteGlossary, getRole, getSop, listGlossary, listPolicies, listSops, publishVersion, saveDraft, setRole, slugify, testVersion, updatePolicy,
  type GlossaryEntry, type Policy, type SopDetail, type SopInput, type SopRole, type SopRow, type SopVersion,
} from '../lib/sop'
import type { TestRun } from './TestLab'
import { api, ApiError } from '../lib/ws'

type Tab = 'sops' | 'policies' | 'glossary'
type Run = { area: string; run_id: string; version: number; r: TestRun }
const card: CSSProperties = { background: '#fff', border: '1px solid var(--line)', borderRadius: 16 }
const groupHead: CSSProperties = { fontSize: 12, fontWeight: 600, color: 'var(--muted)', textTransform: 'uppercase', letterSpacing: '0.04em', padding: '6px 8px 2px' }
const btn: CSSProperties = { minHeight: 44, padding: '0 18px', borderRadius: 10, font: "600 14px 'Inter', sans-serif" }
const input: CSSProperties = { boxSizing: 'border-box', width: '100%', border: '1px solid #C3CADB', borderRadius: 10, padding: '10px 12px', font: "14px 'Inter', sans-serif", color: 'var(--ink)' }
const label: CSSProperties = { fontSize: 14, fontWeight: 600 }
const badge = (live: boolean, big = false): CSSProperties => ({
  fontSize: big ? 13 : 12, fontWeight: 600, borderRadius: 999, padding: big ? '5px 12px' : '2px 8px', whiteSpace: 'nowrap',
  color: live ? 'var(--green)' : 'var(--saffron-ink-2)', background: live ? 'var(--tint-green)' : 'var(--tint-saffron)',
})

export default function SOPs() {
  const [tab, setTab] = useState<Tab>('sops')
  const [role, setRoleState] = useState<SopRole>(getRole)
  return (
    <main style={{ maxWidth: tab === 'sops' ? 1560 : 1100, margin: '0 auto', padding: 24, display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'flex-end', gap: 12 }}>
        <div>
          <h1 style={{ margin: 0, fontFamily: 'var(--font-head)', fontSize: 28 }}>Train Saathi</h1>
          <p style={{ margin: '6px 0 0', fontSize: 15, color: 'var(--muted)' }}>Saathi follows only live SOPs. Write steps in plain words, test them, then publish.</p>
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'center' }}>
          <label style={{ fontSize: 13, color: 'var(--muted)', display: 'flex', alignItems: 'center', gap: 6 }}>
            Acting as
            <select value={role} onChange={(e) => { setRole(e.target.value as SopRole); setRoleState(e.target.value as SopRole) }}
              style={{ minHeight: 40, border: '1px solid #C3CADB', borderRadius: 10, padding: '0 8px', background: '#fff', font: "14px 'Inter', sans-serif" }}>
              <option value="agent">Agent</option><option value="manager">Manager</option>
            </select>
          </label>
          <div role="tablist" aria-label="Knowledge" style={{ display: 'flex', gap: 6, background: '#E6E9F1', borderRadius: 12, padding: 4 }}>
            {([['sops', 'SOPs'], ['policies', 'Policies'], ['glossary', 'Glossary']] as const).map(([t, l]) => (
              <button key={t} type="button" role="tab" aria-selected={tab === t} onClick={() => setTab(t)} style={{
                minHeight: 40, padding: '0 16px', border: 0, borderRadius: 9, font: "600 14px 'Inter', sans-serif",
                background: tab === t ? '#fff' : 'transparent', color: tab === t ? 'var(--navy)' : '#3A4152',
              }}>{l}</button>
            ))}
          </div>
        </div>
      </div>
      {tab === 'sops' && <SopsTab />}
      {tab === 'policies' && <PoliciesTab />}
      {tab === 'glossary' && <GlossaryTab />}
    </main>
  )
}

// ================================================================ SOPs
function SopsTab() {
  const [params, setParams] = useSearchParams()
  const [rows, setRows] = useState<SopRow[] | null>(null)
  const [detail, setDetail] = useState<{ area: string; d: SopDetail; rev: number } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [run, setRun] = useState<Run | null>(null)   // lives here so it survives the editor remounting on a new draft
  const area = params.get('area') ?? rows?.find((r) => r.draft_version)?.area ?? rows?.[0]?.area ?? null
  const rev = useRef(0)

  const loadRows = useCallback(() => listSops().then(setRows).catch((e: Error) => setErr(`Could not load SOPs: ${e.message}`)), [])
  const loadDetail = useCallback((a: string) => getSop(a).then((d) => setDetail({ area: a, d, rev: ++rev.current })).catch((e: Error) => setErr(`Could not load the SOP: ${e.message}`)), [])
  // Something changed area `a` (editor, chat, tests): refresh, and follow the SOP the chat is changing.
  const reload = useCallback(async (a: string) => {
    let rs: SopRow[]
    try { rs = await listSops(); setRows(rs) } catch (e) { setErr(`Could not load SOPs: ${(e as Error).message}`); return }
    // A brand-new SOP whose only draft was discarded is gone: move to the first SOP instead.
    if (!rs.some((r) => r.area === a)) { if (a === area && rs[0]) setParams({ area: rs[0].area }, { replace: true }); return }
    if (a === area) void loadDetail(a)
    else setParams({ area: a }, { replace: true })
  }, [area, loadDetail, setParams])

  // Pin the default pick in the URL so it doesn't jump when drafts come and go.
  useEffect(() => { if (area && !params.get('area')) setParams({ area }, { replace: true }) }, [area, params, setParams])

  useEffect(() => { void loadRows() }, [loadRows])
  useEffect(() => { if (area) void loadDetail(area) }, [area, loadDetail])

  const shown = detail && detail.area === area ? detail : null
  const version = shown ? shown.d.draft ?? shown.d.live : null

  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', gap: 20, alignItems: 'flex-start' }}>
      <SopList rows={rows} selected={area} onSelect={(a) => setParams({ area: a })} onCreated={(a) => { void loadRows(); setParams({ area: a }) }} />
      {err && !version && <div role="alert" style={{ ...card, flex: '999 1 520px', padding: 22, color: 'var(--red-2)' }}>{err}</div>}
      {!err && !version && <div style={{ ...card, flex: '999 1 520px', padding: 22, color: 'var(--muted)' }}>Loading…</div>}
      {version && shown && <Editor key={`${version.area}:${version.version}:${shown.rev}`} v={version} d={shown.d} onSaved={() => void reload(version.area)} run={run?.area === version.area ? run : null} setRun={setRun} />}
      <TrainSaathi area={area} title={version?.title} draftVersion={shown?.d.draft?.version ?? null} history={shown?.d.history ?? []} onChange={reload} />
    </div>
  )
}

function SopList({ rows, selected, onSelect, onCreated }: { rows: SopRow[] | null; selected: string | null; onSelect: (a: string) => void; onCreated: (a: string) => void }) {
  const [adding, setAdding] = useState(false)
  const [title, setTitle] = useState('')
  const [group, setGroup] = useState(GROUPS[0])
  const [step, setStep] = useState('')
  const [err, setErr] = useState<string | null>(null)
  const groups = [...GROUPS, ...new Set((rows ?? []).map((r) => r.group).filter((g) => !GROUPS.includes(g)))]

  async function create() {
    if (!title.trim() || !step.trim()) return
    try {
      // The backend needs at least one step; the rest is filled in the editor.
      const v = await createSop({ title: title.trim(), group, when_to_use: '', steps: [step.trim()], allowed_tools: [], handoff_rules: [], policies: [] })
      setAdding(false); setTitle(''); setStep(''); setErr(null)
      onCreated(v.area)
    } catch (e) { setErr((e as Error).message) }
  }

  return (
    <section aria-label="SOP list" style={{ ...card, flex: '1 1 260px', minWidth: 0, padding: 14, display: 'flex', flexDirection: 'column', gap: 6 }}>
      {!adding ? (
        <button type="button" onClick={() => setAdding(true)} style={{ ...btn, border: '1px dashed #9AA1B2', background: '#fff', color: 'var(--navy)', marginBottom: 6 }}>+ New SOP</button>
      ) : (
        <form onSubmit={(e) => { e.preventDefault(); void create() }} style={{ display: 'flex', flexDirection: 'column', gap: 6, marginBottom: 6 }}>
          <label htmlFor="new-title" style={{ fontSize: 12, color: 'var(--muted)' }}>New SOP name</label>
          <input id="new-title" autoFocus value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. Wrong item delivered" style={input} />
          <label htmlFor="new-step" style={{ fontSize: 12, color: 'var(--muted)' }}>First step</label>
          <input id="new-step" value={step} onChange={(e) => setStep(e.target.value)} placeholder="e.g. Apologise and check the order with get_orders" style={input} />
          <select aria-label="Group" value={group} onChange={(e) => setGroup(e.target.value)} style={{ ...input, minHeight: 40, padding: '0 8px' }}>{GROUPS.map((g) => <option key={g}>{g}</option>)}</select>
          <div style={{ display: 'flex', gap: 6 }}>
            <button type="submit" disabled={!title.trim() || !step.trim()} style={{ ...btn, flex: 1, border: 0, background: 'var(--navy)', color: '#fff' }}>Create draft</button>
            <button type="button" onClick={() => setAdding(false)} style={{ ...btn, border: '1px solid #9AA1B2', background: '#fff', color: '#3A4152' }}>Cancel</button>
          </div>
          {err && <div role="alert" style={{ fontSize: 12, color: 'var(--red-2)' }}>{err}</div>}
        </form>
      )}
      {!rows && <div style={{ fontSize: 13, color: 'var(--muted)', padding: 8 }}>Loading…</div>}
      {groups.map((g) => {
        const items = (rows ?? []).filter((r) => r.group === g)
        if (!items.length) return null
        return (
          <div key={g} style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
            <div style={groupHead}>{g}</div>
            {items.map((r) => {
              const on = r.area === selected
              const hasDraft = r.draft_version != null
              return (
                <button key={r.area} type="button" onClick={() => onSelect(r.area)} aria-current={on ? 'true' : undefined} style={{
                  display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, padding: on ? 8 : 10, borderRadius: 10, fontSize: 14, textAlign: 'left',
                  font: "14px 'Inter', sans-serif", color: 'var(--ink)', background: on ? 'var(--tint-navy)' : 'transparent', border: on ? '2px solid var(--navy)' : 0, minHeight: 44,
                }}>
                  <span style={{ fontWeight: on ? 600 : 400 }}>{r.title}</span>
                  <span style={{ display: 'flex', gap: 4 }}>
                    {r.live_version != null && <span style={badge(true)}>Live</span>}
                    {hasDraft && <span style={badge(false)}>Draft</span>}
                  </span>
                </button>
              )
            })}
          </div>
        )
      })}
    </section>
  )
}

function Editor({ v, d, onSaved, run, setRun }: { v: SopVersion; d: SopDetail; onSaved: () => void; run: Run | null; setRun: (f: (r: Run | null) => Run | null) => void }) {
  const isDraft = v.status === 'draft'
  const [form, setForm] = useState<SopInput>(() => pick(v))
  const [dirty, setDirty] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [moreTools, setMoreTools] = useState(false)
  const [editRules, setEditRules] = useState(false)
  const [justPublished, setJustPublished] = useState(false)
  const [anyway, setAnyway] = useState<{ tests: TestsState } | null>(null)  // the "Publish anyway?" dialog
  const stepRefs = useRef<(HTMLTextAreaElement | null)[]>([])
  const focusLast = useRef(false)

  const set = <K extends keyof SopInput>(k: K, val: SopInput[K]) => { setForm((f) => ({ ...f, [k]: val })); setDirty(true); setMsg(null) }

  // Poll a test run started from the editor.
  useEffect(() => {
    if (!run || run.r.status === 'done' || run.r.status === 'passed' || run.r.status === 'failed' || run.r.status === 'error') return
    const t = setTimeout(async () => {
      try {
        const r = await api<TestRun>(`/api/testlab/runs/${run.run_id}`)
        setRun((x) => (x && x.run_id === run.run_id ? { ...x, r } : x))
        if (r.status !== 'running' && r.status !== 'queued') onSaved()
      } catch (e) { setMsg({ ok: false, text: `Could not read the test run: ${(e as Error).message}` }) }
    }, 1000)
    return () => clearTimeout(t)
  }, [run, onSaved, setRun])

  useEffect(() => {
    if (focusLast.current) { focusLast.current = false; stepRefs.current[form.steps.length - 1]?.focus() }
  }, [form.steps.length])

  async function save(): Promise<SopVersion | null> {
    setBusy('save'); setMsg(null)
    try {
      const r = await saveDraft(v.area, { ...form, steps: form.steps.map((s) => s.trim()).filter(Boolean) })
      setDirty(false)
      if (r.draft.version !== v.version) onSaved()   // a new draft: show it
      const blocking = r.conflicts.filter((c) => c.blocking)
      setMsg(blocking.length ? { ok: false, text: blocking.map((c) => c.message).join(' ') } : { ok: true, text: `Saved as Draft v${r.draft.version}. Live stays as it is.` })
      return r.draft
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }); return null } finally { setBusy(null) }
  }

  async function test() {
    let target: SopVersion | null = isDraft ? v : null
    if (dirty || !isDraft) target = await save()
    if (!target) return
    setBusy('test')
    try {
      const { run_id } = await testVersion(v.area, target.version)
      setRun(() => ({ area: v.area, run_id, version: target.version, r: { status: 'running', results: [] } }))
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }) } finally { setBusy(null) }
  }

  // Publish: straight away when the latest tests passed; otherwise "Publish anyway?" first (override + note).
  async function publish(override?: { note: string }) {
    setBusy('publish'); setMsg(null)
    try {
      const r = await publishVersion(v.area, v.version, override ? { override: true, note: override.note.trim() || 'No note given' } : undefined)
      setAnyway(null)
      setJustPublished(true)
      const label = overrideLabel(r)
      if (label) setMsg({ ok: true, text: `${label}. Live v${r.version} from the next call.` })
      onSaved()
    } catch (e) {
      const m = (e as Error).message
      // The server says the tests didn't pass (or were edited since): ask with its numbers.
      if (e instanceof ApiError && e.code === 'tests_required' && e.body?.can_override) { setAnyway({ tests: e.body.tests as TestsState }); return }
      setAnyway(null)
      setMsg({ ok: false, text: /manager/i.test(m) ? 'A manager has to publish this SOP. Switch “Acting as” to Manager if you are one.' : m })
    } finally { setBusy(null) }
  }

  /** What we know locally about the tests on this draft (the server's 409 has the final word). */
  function localTests(): TestsState {
    if (run && run.version === v.version && runDone) {
      const total = run.r.results.length, ok = run.r.results.filter((r) => r.pass).length
      return { tested: total > 0, passed: total > 0 && ok === total, tests_passed: ok, tests_total: total, run_id: run.run_id }
    }
    const t = v.last_test
    return t ? { tested: true, passed: t.passed, tests_passed: t.passed_count, tests_total: t.total, run_id: t.run_id } : { tested: false, passed: false, tests_passed: null, tests_total: null, run_id: null }
  }

  const runDone = run && run.r.status !== 'running' && run.r.status !== 'queued'
  const runPassed = !!runDone && run!.r.results.length > 0 && run!.r.results.every((r) => r.pass)
  const tested = isDraft && !dirty && (v.last_test?.passed || (runPassed && run!.version === v.version))
  const live = !isDraft || justPublished
  const testing = !!run && !runDone && run.version === v.version
  const canPublish = isDraft && !live && !dirty && !testing
  const hint = live ? 'Live. Saathi uses this from the next call.' : dirty ? 'Unsaved changes. Save or test them first.' : testing ? 'Tests are running…' : tested ? 'Ready to publish.' : 'Tests first is best. You can still publish anyway.'
  const selected = form.allowed_tools
  const others = ALL_TOOLS.filter((t) => !selected.includes(t))

  return (
    <section aria-label="SOP editor" style={{ ...card, flex: '999 1 520px', minWidth: 0, padding: 22, display: 'flex', flexDirection: 'column', gap: 18 }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', gap: 10, alignItems: 'flex-start' }}>
        <div>
          <h2 style={{ margin: 0, fontSize: 22 }}>{form.title}</h2>
          <Provenance v={v} />
          {isDraft && d.live && <div style={{ fontSize: 13, color: 'var(--muted)', marginTop: 6 }}>Calls use Live v{d.live.version} until this draft is published.</div>}
        </div>
        <span style={badge(live, true)}>{live ? 'Live' : 'Draft'} v{v.version}</span>
      </div>

      <div>
        <label htmlFor="when" style={label}>When to use</label>
        <textarea id="when" rows={2} value={form.when_to_use} onChange={(e) => set('when_to_use', e.target.value)} style={{ ...input, marginTop: 6, resize: 'vertical' }} />
      </div>

      <div>
        <div style={label} id="steps-h">Steps</div>
        <ol aria-labelledby="steps-h" style={{ margin: '8px 0 0', padding: 0, listStyle: 'none', display: 'flex', flexDirection: 'column', gap: 8 }}>
          {form.steps.map((s, i) => (
            <li key={i} style={{ display: 'flex', gap: 10, alignItems: 'center', border: '1px solid var(--line)', borderRadius: 10, padding: '6px 8px 6px 12px', fontSize: 14 }}>
              <span aria-hidden="true" style={{ width: 24, height: 24, flexShrink: 0, borderRadius: '50%', background: 'var(--navy)', color: '#fff', fontSize: 12, fontWeight: 700, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>{i + 1}</span>
              <textarea ref={(el) => { stepRefs.current[i] = el }} aria-label={`Step ${i + 1}`} rows={1} value={s}
                onChange={(e) => set('steps', form.steps.map((x, j) => (j === i ? e.target.value : x)))}
                style={{ flex: 1, minWidth: 0, border: 0, resize: 'none', font: "14px 'Inter', sans-serif", color: 'var(--ink)', padding: '4px 0', fieldSizing: 'content' } as CSSProperties} />
              <button type="button" aria-label={`Remove step ${i + 1}`} onClick={() => set('steps', form.steps.filter((_, j) => j !== i))}
                style={{ flexShrink: 0, width: 32, height: 32, border: 0, borderRadius: 8, background: 'transparent', color: 'var(--muted)', fontSize: 18 }}>×</button>
            </li>
          ))}
        </ol>
        <button type="button" onClick={() => { focusLast.current = true; set('steps', [...form.steps, '']) }}
          style={{ marginTop: 8, minHeight: 40, padding: '0 14px', border: '1px dashed #9AA1B2', borderRadius: 10, background: '#fff', color: 'var(--navy)', font: "600 13px 'Inter', sans-serif" }}>+ Add step</button>
      </div>

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 18 }}>
        <div style={{ flex: '1 1 300px', minWidth: 0 }}>
          <div style={label}>Allowed tools</div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginTop: 8, fontSize: 12, fontFamily: 'ui-monospace, monospace' }}>
            {[...selected, ...(moreTools ? others : others.slice(0, 1))].map((t) => {
              const on = selected.includes(t)
              return (
                <button key={t} type="button" aria-pressed={on} onClick={() => set('allowed_tools', on ? selected.filter((x) => x !== t) : [...selected, t])} style={{
                  border: 0, borderRadius: 8, padding: '6px 10px', font: "12px ui-monospace, monospace", minHeight: 30,
                  background: on ? 'var(--navy)' : 'var(--tint-grey)', color: on ? '#fff' : 'var(--muted)',
                }}>{t}</button>
              )
            })}
            {others.length > 1 && (
              <button type="button" onClick={() => setMoreTools(!moreTools)} style={{ border: 0, borderRadius: 8, padding: '6px 10px', font: "12px ui-monospace, monospace", background: 'var(--tint-grey)', color: 'var(--muted)', minHeight: 30 }}>
                {moreTools ? 'Show less' : `+ ${others.length - 1} more`}
              </button>
            )}
          </div>
          <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 6 }}>Tap to allow or remove. Modes still come from Settings; an SOP can never grant more.</div>
        </div>
        <div style={{ flex: '1 1 260px', minWidth: 0 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
            <div style={label}>Hand to a person when</div>
            <button type="button" onClick={() => setEditRules(!editRules)} style={{ border: 0, background: 'transparent', color: 'var(--navy)', font: "600 13px 'Inter', sans-serif", textDecoration: 'underline', minHeight: 32 }}>{editRules ? 'Done' : 'Edit'}</button>
          </div>
          {editRules ? (
            <>
              <textarea aria-label="Hand to a person when (one per line)" rows={3} value={form.handoff_rules.join('\n')} onChange={(e) => set('handoff_rules', e.target.value.split('\n'))} style={{ ...input, marginTop: 6 }} />
              <label htmlFor="pols" style={{ ...label, display: 'block', marginTop: 10 }}>Policies cited</label>
              <input id="pols" value={form.policies.join(', ')} onChange={(e) => set('policies', e.target.value.split(/[,\s]+/).map((x) => x.toUpperCase()).filter(Boolean))} style={{ ...input, marginTop: 6 }} />
            </>
          ) : (
            <>
              <ul style={{ margin: '8px 0 0', paddingLeft: 18, fontSize: 14, color: '#3A4152', lineHeight: 1.6 }}>
                {form.handoff_rules.filter(Boolean).map((r, i) => <li key={i}>{r}</li>)}
                {!form.handoff_rules.filter(Boolean).length && <li style={{ listStyle: 'none', marginLeft: -18, color: 'var(--muted)' }}>None</li>}
              </ul>
              <div style={{ ...label, marginTop: 10 }}>Policies cited</div>
              <div style={{ fontSize: 13, color: 'var(--navy)', marginTop: 4 }}>{form.policies.join(' · ') || '–'}</div>
            </>
          )}
        </div>
      </div>

      <TestBanner run={run} v={v} dirty={dirty} />
      {msg && <div role={msg.ok ? 'status' : 'alert'} style={{ fontSize: 14, color: msg.ok ? 'var(--navy)' : 'var(--red-2)', background: msg.ok ? 'var(--tint-navy)' : '#FBEDEC', borderRadius: 10, padding: 12 }}>{msg.text}</div>}

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10, borderTop: '1px solid #EEF0F4', paddingTop: 16 }}>
        <button type="button" disabled={busy != null || (!!run && !runDone)} onClick={test} style={{ ...btn, border: '1px solid var(--navy)', background: '#fff', color: 'var(--navy)' }}>
          {busy === 'test' ? 'Starting…' : run && !runDone ? 'Testing…' : 'Test in Test Call Lab'}
        </button>
        <button type="button" disabled={busy != null || !dirty} onClick={save} style={{ ...btn, border: '1px solid #9AA1B2', background: '#fff', color: '#3A4152' }}>{busy === 'save' ? 'Saving…' : 'Save draft'}</button>
        <button type="button" onClick={() => { if (!canPublish || busy) return; if (tested) void publish(); else setAnyway({ tests: localTests() }) }} aria-disabled={!canPublish || busy != null}
          style={{ ...btn, border: 0, background: canPublish ? (tested ? 'var(--green)' : 'var(--saffron-ink-2)') : '#8A91A3', color: '#fff', cursor: canPublish ? 'pointer' : 'not-allowed' }}>{busy === 'publish' ? 'Publishing…' : tested || !canPublish ? 'Publish' : 'Publish…'}</button>
        <span style={{ alignSelf: 'center', fontSize: 13, color: live ? 'var(--green)' : 'var(--muted)', fontWeight: live ? 600 : 400 }}>{hint}</span>
      </div>
      {anyway && <PublishAnyway tests={anyway.tests} version={v.version} busy={busy === 'publish'} onCancel={() => setAnyway(null)} onPublish={(note) => void publish({ note })} />}
    </section>
  )
}

function pick(v: SopVersion): SopInput {
  return { area: v.area, title: v.title, group: v.group, when_to_use: v.when_to_use ?? '', steps: [...(v.steps ?? [])], allowed_tools: [...(v.allowed_tools ?? [])], handoff_rules: [...(v.handoff_rules ?? [])], policies: [...(v.policies ?? [])] }
}

function Provenance({ v }: { v: SopVersion }) {
  const text = v.drafted_from ? `Drafted by the Insights agent from ${v.drafted_from.calls} calls people resolved this week`
    : v.source === 'sop_manager' && v.request_text ? `Drafted by the SOP Manager from: “${v.request_text}”`
    : v.source === 'insights' ? 'Drafted by the Insights agent' : null
  if (!text) return null
  return <div style={{ fontSize: 13, color: 'var(--saffron-ink-2)', background: 'var(--tint-saffron)', borderRadius: 8, padding: '6px 10px', marginTop: 8, display: 'inline-block' }}>{text}</div>
}

function TestBanner({ run, v, dirty }: { run: Run | null; v: SopVersion; dirty: boolean }) {
  if (run && run.version === v.version) {
    const { results, status } = run.r
    const passed = results.filter((r) => r.pass).length
    if (status === 'running' || status === 'queued') {
      return <div role="status" style={{ fontSize: 14, color: 'var(--navy)', background: 'var(--tint-navy)', borderRadius: 10, padding: 12 }}>Test Call Lab is calling Saathi with the draft… {results.filter((r) => r.pass != null).length} of {results.length || "the"} test calls done.</div>
    }
    const ok = results.length > 0 && passed === results.length
    const names = results.map((r) => r.name ?? r.persona_id).join('; ')
    return (
      <div role="status" style={{ fontSize: 14, color: ok ? 'var(--green)' : 'var(--red-2)', background: ok ? 'var(--tint-green)' : '#FBEDEC', borderRadius: 10, padding: 12 }}>
        Test Call Lab: {passed} of {results.length} test calls passed{names ? ` (${names})` : ''}. <Link to={`/testlab?run=${run.run_id}`} style={{ color: 'inherit' }}>See scorecards</Link>
      </div>
    )
  }
  if (v.last_test && v.status === 'draft' && !dirty) {
    const t = v.last_test
    return (
      <div role="status" style={{ fontSize: 14, color: t.passed ? 'var(--green)' : 'var(--red-2)', background: t.passed ? 'var(--tint-green)' : '#FBEDEC', borderRadius: 10, padding: 12 }}>
        Test Call Lab: {t.passed_count} of {t.total} test calls passed on Draft v{v.version}. <Link to={`/testlab?run=${t.run_id}`} style={{ color: 'inherit' }}>See scorecards</Link>
      </div>
    )
  }
  return null
}

// ================================================================ Policies
function PoliciesTab() {
  const [rows, setRows] = useState<Policy[] | null>(null)
  const [editing, setEditing] = useState<string | null>(null)
  const [text, setText] = useState('')
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { listPolicies().then(setRows).catch((e: Error) => setErr(e.message)) }, [])

  async function save(p: Policy) {
    try {
      const u = await updatePolicy(p.id, { text })
      setRows((r) => r && r.map((x) => (x.id === p.id ? u : x)))
      setEditing(null)
    } catch (e) { setErr((e as Error).message) }
  }

  return (
    <section aria-label="Policies" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      <p style={{ margin: 0, fontSize: 14, color: 'var(--muted)' }}>Saathi cites these IDs on every call. Changes are audited and apply from the next call.</p>
      {err && <div role="alert" style={{ fontSize: 14, color: 'var(--red-2)' }}>{err}</div>}
      {!rows && !err && <div style={{ color: 'var(--muted)' }}>Loading…</div>}
      {rows?.map((p) => (
        <div key={p.id} style={{ ...card, borderRadius: 12, padding: 14, display: 'flex', gap: 14, alignItems: 'flex-start', flexWrap: 'wrap' }}>
          <span style={{ fontFamily: 'ui-monospace, monospace', fontSize: 12, color: 'var(--navy)', background: 'var(--tint-navy)', borderRadius: 8, padding: '5px 8px', flexShrink: 0 }}>{p.id}</span>
          <div style={{ flex: '1 1 300px', minWidth: 0 }}>
            <div style={{ fontWeight: 600, fontSize: 15 }}>{p.title}</div>
            {editing === p.id ? (
              <>
                <textarea aria-label={`${p.id} text`} rows={3} value={text} onChange={(e) => setText(e.target.value)} style={{ ...input, marginTop: 6 }} />
                <div style={{ display: 'flex', gap: 8, marginTop: 8 }}>
                  <button type="button" onClick={() => save(p)} style={{ ...btn, minHeight: 40, border: 0, background: 'var(--navy)', color: '#fff' }}>Save</button>
                  <button type="button" onClick={() => setEditing(null)} style={{ ...btn, minHeight: 40, border: '1px solid #9AA1B2', background: '#fff', color: '#3A4152' }}>Cancel</button>
                </div>
              </>
            ) : <div style={{ fontSize: 14, color: '#3A4152', marginTop: 4 }}>{p.text}</div>}
          </div>
          {editing !== p.id && <button type="button" onClick={() => { setEditing(p.id); setText(p.text) }} style={{ ...btn, minHeight: 40, border: '1px solid #9AA1B2', background: '#fff', color: '#3A4152' }}>Edit</button>}
        </div>
      ))}
    </section>
  )
}

// ================================================================ Glossary
function GlossaryTab() {
  const [rows, setRows] = useState<GlossaryEntry[] | null>(null)
  const [term, setTerm] = useState('')
  const [kind, setKind] = useState('place')
  const [note, setNote] = useState('')
  const [err, setErr] = useState<string | null>(null)
  useEffect(() => { listGlossary().then(setRows).catch((e: Error) => setErr(e.message)) }, [])
  const kinds = ['place', 'pincode', 'courier', 'product', 'term']

  async function add() {
    if (!term.trim()) return
    try {
      const g = await addGlossary({ term: term.trim(), kind, note: note.trim() || undefined })
      setRows((r) => [...(r ?? []), g]); setTerm(''); setNote(''); setErr(null)
    } catch (e) { setErr((e as Error).message) }
  }
  async function remove(g: GlossaryEntry) {
    try { await deleteGlossary(slugify(g)); setRows((r) => r && r.filter((x) => x !== g)) } catch (e) { setErr((e as Error).message) }
  }

  const th: CSSProperties = { padding: 8, fontWeight: 600 }
  const td: CSSProperties = { padding: '8px' }
  return (
    <section aria-label="Glossary" style={{ ...card, borderRadius: 14, padding: 18, display: 'flex', flexDirection: 'column', gap: 12 }}>
      <p style={{ margin: 0, fontSize: 14, color: 'var(--muted)' }}>Names Saathi must hear and say right: places, pincodes, couriers, products. Loaded into every call.</p>
      <form onSubmit={(e) => { e.preventDefault(); void add() }} style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
        <input aria-label="Term" value={term} onChange={(e) => setTerm(e.target.value)} placeholder="Term, e.g. Whitefield" style={{ ...input, flex: '2 1 180px', width: 'auto' }} />
        <select aria-label="Kind" value={kind} onChange={(e) => setKind(e.target.value)} style={{ ...input, flex: '1 1 120px', width: 'auto' }}>{kinds.map((k) => <option key={k}>{k}</option>)}</select>
        <input aria-label="Note" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note (optional)" style={{ ...input, flex: '3 1 200px', width: 'auto' }} />
        <button type="submit" disabled={!term.trim()} style={{ ...btn, border: 0, background: 'var(--navy)', color: '#fff' }}>Add</button>
      </form>
      {err && <div role="alert" style={{ fontSize: 14, color: 'var(--red-2)' }}>{err}</div>}
      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', minWidth: 520, borderCollapse: 'collapse', fontSize: 14 }}>
          <thead><tr style={{ textAlign: 'left', color: 'var(--muted)', fontSize: 12, textTransform: 'uppercase', letterSpacing: '0.04em' }}><th style={th}>Term</th><th style={th}>Kind</th><th style={th}>Note</th><th style={th}><span className="sr">Actions</span></th></tr></thead>
          <tbody>
            {rows?.map((g) => (
              <tr key={g.term} style={{ borderTop: '1px solid #EEF0F4' }}>
                <td style={{ ...td, fontWeight: 600 }}>{g.term}</td><td style={td}>{g.kind}</td><td style={{ ...td, color: '#3A4152' }}>{g.note ?? ''}</td>
                <td style={{ ...td, textAlign: 'right' }}><button type="button" onClick={() => remove(g)} aria-label={`Remove ${g.term}`} style={{ border: 0, background: 'transparent', color: 'var(--muted)', font: "600 13px 'Inter', sans-serif", minHeight: 32 }}>Remove</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows && <div style={{ fontSize: 12, color: 'var(--muted)' }}>{rows.length} entries</div>}
    </section>
  )
}
