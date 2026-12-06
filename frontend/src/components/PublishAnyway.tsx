// "Publish anyway?" (6 Dec): shown when a draft's latest tests failed or never ran. Publishing then sends
// override + note (POST /api/sops/{area}/versions/{v}/publish or /ws/sop publish); history records it.
import { useState } from 'react'
import { Link } from 'react-router-dom'
import type { TestsState } from '../lib/sop'

/** "2 of 3 test calls failed (see scorecards). Publish anyway?" with an optional note. */
export default function PublishAnyway({ tests, version, busy, onCancel, onPublish }: { tests: TestsState; version: number; busy: boolean; onCancel: () => void; onPublish: (note: string) => void }) {
  const [note, setNote] = useState('')
  const failed = (tests.tests_total ?? 0) - (tests.tests_passed ?? 0)
  const head = !tests.tested || !tests.tests_total
    ? (tests.stale ? `Draft v${version} changed after its last test run, so it has no tests on this version.` : `No test calls have run on Draft v${version}.`)
    : failed > 0 ? `${failed} of ${tests.tests_total} test calls failed` : `${tests.tests_passed} of ${tests.tests_total} test calls passed, but the server wants a fresh run`
  return (
    <div style={{ position: 'fixed', inset: 0, zIndex: 900, background: 'rgba(15, 26, 61, 0.55)', display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16 }}
      onKeyDown={(e) => { if (e.key === 'Escape' && !busy) onCancel() }} onClick={(e) => { if (e.target === e.currentTarget && !busy) onCancel() }}>
      <form role="alertdialog" aria-modal="true" aria-labelledby="anyway-h" onSubmit={(e) => { e.preventDefault(); onPublish(note) }}
        style={{ width: '100%', maxWidth: 460, background: '#fff', color: 'var(--ink)', borderRadius: 16, padding: 22, display: 'flex', flexDirection: 'column', gap: 12, boxShadow: '0 12px 40px rgba(0,0,0,0.25)' }}>
        <h2 id="anyway-h" style={{ margin: 0, fontSize: 18 }}>Publish anyway?</h2>
        <p style={{ margin: 0, fontSize: 14, color: '#3A4152', lineHeight: 1.5 }}>
          {head}{tests.tests_total && failed > 0 && tests.run_id ? <> (<Link to={`/testlab?run=${tests.run_id}`}>see scorecards</Link>)</> : null}. Publish anyway?
          <span style={{ display: 'block', marginTop: 6, fontSize: 13, color: 'var(--muted)' }}>Saathi uses it from the next call. Version history and the audit log will say it was published {tests.tests_total ? `with ${tests.tests_passed}/${tests.tests_total} tests passing` : 'without tests'}.</span>
        </p>
        <label htmlFor="anyway-note" style={{ fontSize: 13, fontWeight: 600 }}>Note <span style={{ fontWeight: 400, color: 'var(--muted)' }}>(optional): why publish now?</span></label>
        <textarea id="anyway-note" rows={2} value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} placeholder="e.g. the failing call is a Gemini timeout, not the SOP"
          style={{ border: '1px solid #9AA1B2', borderRadius: 10, padding: '8px 12px', font: "14px 'Inter', sans-serif", resize: 'vertical' }} />
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10 }}>
          <button type="button" autoFocus onClick={onCancel} disabled={busy} style={{ minHeight: 44, padding: '0 16px', border: '1px solid #9AA1B2', borderRadius: 10, background: '#fff', color: '#3A4152', font: "600 14px 'Inter', sans-serif" }}>Cancel</button>
          <button type="submit" disabled={busy} style={{ minHeight: 44, padding: '0 18px', border: 0, borderRadius: 10, background: 'var(--saffron-ink-2)', color: '#fff', font: "600 14px 'Inter', sans-serif" }}>{busy ? 'Publishing…' : 'Publish anyway'}</button>
        </div>
      </form>
    </div>
  )
}
