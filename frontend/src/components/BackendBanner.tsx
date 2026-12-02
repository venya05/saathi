// "Backend offline" banner, on every page. In a production build the pages never fall back to sample data,
// so this is what people see instead when the backend can't be reached.
import { useState } from 'react'
import { checkBackend, useBackendStatus } from '../lib/backend'
import { API_BASE } from '../lib/ws'

export default function BackendBanner() {
  const status = useBackendStatus()
  const [busy, setBusy] = useState(false)
  if (status !== 'offline') return null
  const where = API_BASE ? new URL(API_BASE).host : 'this site'
  return (
    <div role="alert" style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'center', gap: 12, padding: '10px 16px', background: '#8C2232', color: '#fff', fontSize: 14 }}>
      <span><strong>Backend offline.</strong> Saathi can't reach its server ({where}), so pages show no live data. Retrying every 10 s.</span>
      <button type="button" disabled={busy} onClick={() => { setBusy(true); void checkBackend().finally(() => setBusy(false)) }}
        style={{ minHeight: 32, padding: '0 14px', border: '1px solid #fff', borderRadius: 8, background: 'transparent', color: '#fff', font: "600 13px 'Inter', sans-serif" }}>
        {busy ? 'Checking…' : 'Retry now'}
      </button>
    </div>
  )
}
