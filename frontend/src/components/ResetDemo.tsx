// "Reset demo" in the console header, for a Supervisor only (the "You are" switch). Calls POST /api/demo/reset
// (docs/API.md): orders, SOPs and memories for the demo customers go back to the seed state. Settings, the call log
// and audit are kept. Sends X-Saathi-Role: manager (the backend's role for it) and the demo access code (api()).
import { useEffect, useState } from 'react'
import { getName, useIdentity } from '../lib/identity'
import { bumpReset } from '../lib/reset'
import { api, ApiError } from '../lib/ws'

type ResetResult = { sops?: { live?: string[] }; memories?: { memory_bank?: number | string; local?: number }; took_ms?: number }


const btn = (primary: boolean) => ({
  minHeight: 44, padding: '0 16px', borderRadius: 10, font: "600 14px 'Inter', sans-serif", cursor: 'pointer',
  border: primary ? 0 : '1px solid #9AA1B2', background: primary ? 'var(--navy)' : '#fff', color: primary ? '#fff' : '#3A4152',
} as const)

export default function ResetDemo() {
  const me = useIdentity()
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [liveCall, setLiveCall] = useState(false)  // 409: a call is live; offer "Reset anyway"
  const [toast, setToast] = useState<string | null>(null)

  useEffect(() => {
    if (!toast) return
    const t = window.setTimeout(() => setToast(null), 5000)
    return () => window.clearTimeout(t)
  }, [toast])

  if (me.role !== 'supervisor') return toast ? <Toast text={toast} /> : null

  function close() { if (!busy) { setOpen(false); setError(null); setLiveCall(false) } }

  async function reset(force: boolean) {
    setBusy(true); setError(null)
    const name = getName()
    try {
      const r = await api<ResetResult>(`/api/demo/reset${force ? '?force=1' : ''}`, {
        method: 'POST',
        headers: { 'X-Saathi-Role': 'manager', 'X-Saathi-Name': /^[\x20-\x7e]*$/.test(name) ? name : encodeURIComponent(name) },
      })
      setOpen(false); setLiveCall(false)
      const secs = r.took_ms != null ? ` in ${(r.took_ms / 1000).toFixed(1)} s` : ''
      setToast(`Demo reset${secs}. Orders, SOPs and memories are back to the start.`)
      bumpReset()
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) { setLiveCall(true); setError('A call is live right now. Resetting will change its customer data mid-call.') }
      else if (e instanceof ApiError && e.status === 403) setError('Only a manager can reset the demo.')
      else setError(e instanceof Error ? e.message : 'Reset failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <button type="button" onClick={() => setOpen(true)} title="Reset the demo customers to the start"
        style={{ minHeight: 36, padding: '0 12px', border: '1px solid rgba(255,255,255,.35)', borderRadius: 999, background: 'transparent', color: '#fff', font: "500 13px 'Inter', sans-serif", cursor: 'pointer' }}>
        Reset demo
      </button>
      {open && (
        <div style={{ position: 'fixed', inset: 0, zIndex: 900, background: 'rgba(15, 26, 61, 0.55)', display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16 }}
          onKeyDown={(e) => { if (e.key === 'Escape') close() }} onClick={(e) => { if (e.target === e.currentTarget) close() }}>
          <div role="alertdialog" aria-modal="true" aria-labelledby="reset-h" aria-describedby="reset-d"
            style={{ width: '100%', maxWidth: 420, background: '#fff', color: 'var(--ink)', borderRadius: 16, padding: 22, display: 'flex', flexDirection: 'column', gap: 12, boxShadow: '0 12px 40px rgba(0,0,0,0.25)' }}>
            <h2 id="reset-h" style={{ margin: 0, fontSize: 18 }}>Reset the demo?</h2>
            <p id="reset-d" style={{ margin: 0, fontSize: 14, color: '#3A4152', lineHeight: 1.5 }}>
              Resets orders, SOPs and memories for the demo customers.
              <span style={{ display: 'block', marginTop: 6, fontSize: 13, color: 'var(--muted)' }}>Settings, the call log (Dashboard) and the audit log are kept.</span>
            </p>
            {error && <div role="alert" style={{ fontSize: 13, color: 'var(--saffron-ink-2)', background: 'var(--tint-saffron)', borderRadius: 10, padding: '10px 12px' }}>{error}</div>}
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, flexWrap: 'wrap' }}>
              <button type="button" autoFocus onClick={close} disabled={busy} style={btn(false)}>Cancel</button>
              <button type="button" onClick={() => void reset(liveCall)} disabled={busy} style={{ ...btn(true), opacity: busy ? 0.7 : 1 }}>
                {busy ? 'Resetting…' : liveCall ? 'Reset anyway' : 'Reset demo'}
              </button>
            </div>
          </div>
        </div>
      )}
      {toast && <Toast text={toast} />}
    </>
  )
}

function Toast({ text }: { text: string }) {
  return (
    <div role="status" style={{ position: 'fixed', bottom: 24, left: '50%', transform: 'translateX(-50%)', zIndex: 950, background: 'var(--green)', color: '#fff', borderRadius: 12, padding: '12px 18px', font: "500 14px 'Inter', sans-serif", boxShadow: '0 8px 24px rgba(0,0,0,0.2)', maxWidth: 'calc(100vw - 32px)' }}>
      ✓ {text}
    </div>
  )
}
