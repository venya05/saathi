// One-time "demo access code" dialog. Opens only when the deployed backend refuses an action for a missing or wrong
// code; the code is then kept in this browser (localStorage) and the action is retried.
import { useState } from 'react'
import { answerCode, useCodePrompt } from '../lib/access'

export default function AccessCodePrompt() {
  const ask = useCodePrompt()
  const [code, setCode] = useState('')
  if (!ask) return null
  const done = (c: string | null) => { setCode(''); answerCode(c) }
  return (
    <div style={{ position: 'fixed', inset: 0, zIndex: 1000, background: 'rgba(15, 26, 61, 0.55)', display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16 }}
      onKeyDown={(e) => { if (e.key === 'Escape') done(null) }}>
      <form role="dialog" aria-modal="true" aria-labelledby="code-h" onSubmit={(e) => { e.preventDefault(); if (code.trim()) done(code) }}
        style={{ width: '100%', maxWidth: 400, background: '#fff', color: 'var(--ink)', borderRadius: 16, padding: 22, display: 'flex', flexDirection: 'column', gap: 12, boxShadow: '0 12px 40px rgba(0,0,0,0.25)' }}>
        <h2 id="code-h" style={{ margin: 0, fontSize: 18 }}>Demo access code</h2>
        <p style={{ margin: 0, fontSize: 14, color: '#3A4152', lineHeight: 1.5 }}>{ask.message}</p>
        <label htmlFor="demo-code" style={{ fontSize: 13, fontWeight: 600 }}>Access code</label>
        <input id="demo-code" autoFocus value={code} onChange={(e) => setCode(e.target.value)} autoComplete="off" spellCheck={false}
          style={{ minHeight: 44, border: '1px solid #9AA1B2', borderRadius: 10, padding: '0 12px', font: "15px 'Inter', sans-serif" }} />
        <div style={{ fontSize: 12, color: 'var(--muted)' }}>Saved in this browser, so you're asked only once.</div>
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10 }}>
          <button type="button" onClick={() => done(null)} style={{ minHeight: 44, padding: '0 16px', border: '1px solid #9AA1B2', borderRadius: 10, background: '#fff', color: '#3A4152', font: "600 14px 'Inter', sans-serif" }}>Cancel</button>
          <button type="submit" disabled={!code.trim()} style={{ minHeight: 44, padding: '0 18px', border: 0, borderRadius: 10, background: 'var(--navy)', color: '#fff', font: "600 14px 'Inter', sans-serif" }}>Continue</button>
        </div>
      </form>
    </div>
  )
}
