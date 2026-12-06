// "Call Saathi yourself" / "Test by calling yourself": pick Ramesh or Priya, then the call screen opens in a new tab
// in sandbox mode (lib/sandbox.ts). On the SOPs page it tests the open draft; in Test Call Lab, the live SOPs.
import { useState, type CSSProperties } from 'react'
import { openSandboxCall, SANDBOX_CALLERS, type SandboxTarget } from '../lib/sandbox'

export default function CallYourself({ label, target, disabled, style, note }: { label: string; target?: SandboxTarget; disabled?: boolean; style?: CSSProperties; note?: string }) {
  const [open, setOpen] = useState(false)
  return (
    <div style={{ position: 'relative', display: 'inline-flex', flexDirection: 'column' }}>
      <button type="button" disabled={disabled} aria-expanded={open} onClick={() => setOpen(!open)} style={style}>📞 {label}</button>
      {open && (
        <div role="dialog" aria-label="Call as" style={{ position: 'absolute', top: 'calc(100% + 6px)', left: 0, zIndex: 50, minWidth: 250, background: '#fff', border: '1px solid var(--line)', borderRadius: 12, padding: 12, boxShadow: '0 8px 24px rgba(0,0,0,0.15)', display: 'flex', flexDirection: 'column', gap: 8 }}
          onKeyDown={(e) => { if (e.key === 'Escape') setOpen(false) }}>
          <div style={{ fontSize: 13, fontWeight: 600 }}>Call as</div>
          {SANDBOX_CALLERS.map((c) => (
            <button key={c.id} type="button" onClick={() => { setOpen(false); openSandboxCall(c, target) }}
              style={{ minHeight: 40, textAlign: 'left', padding: '0 12px', border: '1px solid var(--navy)', borderRadius: 10, background: '#fff', color: 'var(--navy)', font: "600 14px 'Inter', sans-serif", cursor: 'pointer' }}>
              {c.name} <span style={{ fontWeight: 400, color: 'var(--muted)' }}>· {c.lang}</span>
            </button>
          ))}
          <div style={{ fontSize: 12, color: 'var(--muted)', lineHeight: 1.4 }}>
            {note ?? 'Opens the call screen in a new tab.'} Sandbox: nothing real changes. A real voice call (~₹25); scored when you hang up.
          </div>
        </div>
      )}
    </div>
  )
}
