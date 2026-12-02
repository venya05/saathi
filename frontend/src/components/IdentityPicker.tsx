// "You are: Asha · Agent" in the header. Click to change the name and console role; saved per browser and per
// window (lib/identity.ts) and sent to the server in `hello` on /ws/console.
import { useState } from 'react'
import { ROLE_LABEL, setIdentity, useIdentity, type ConsoleRole } from '../lib/identity'

const ROLES: ConsoleRole[] = ['agent', 'supervisor']

export default function IdentityPicker() {
  const me = useIdentity()
  const [editing, setEditing] = useState(false)
  const [name, setName] = useState(me.name)
  const [role, setRole] = useState<ConsoleRole>(me.role)

  function open() { setName(me.name); setRole(me.role); setEditing(true) }
  function save() { setIdentity({ name, role }); setEditing(false) }

  if (!editing) {
    return (
      <button type="button" onClick={open} title="Change who you are in this window"
        style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minHeight: 36, padding: '0 12px', border: '1px solid rgba(255,255,255,.35)', borderRadius: 999, background: 'transparent', color: '#fff', font: "500 13px 'Inter', sans-serif", cursor: 'pointer' }}>
        <span style={{ color: 'var(--on-navy)' }}>You are:</span>
        <strong style={{ fontWeight: 600 }}>{me.name}</strong>
        <span aria-hidden="true" style={{ color: 'var(--on-navy)' }}>·</span>
        <span>{ROLE_LABEL[me.role]}</span>
        <span aria-hidden="true" style={{ color: 'var(--on-navy)', fontSize: 11 }}>✎</span>
      </button>
    )
  }

  return (
    <form onSubmit={(e) => { e.preventDefault(); save() }} onKeyDown={(e) => { if (e.key === 'Escape') setEditing(false) }}
      aria-label="You are" style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 6, fontSize: 13 }}>
      <label htmlFor="you-are-name" style={{ color: 'var(--on-navy)' }}>You are:</label>
      <input id="you-are-name" autoFocus value={name} maxLength={40} onChange={(e) => setName(e.target.value)} placeholder="Your name"
        style={{ width: 120, minHeight: 34, border: 0, borderRadius: 8, padding: '0 10px', font: "14px 'Inter', sans-serif" }} />
      <div role="group" aria-label="Role" style={{ display: 'flex', border: '1px solid rgba(255,255,255,.35)', borderRadius: 8, overflow: 'hidden' }}>
        {ROLES.map((r) => (
          <button key={r} type="button" aria-pressed={role === r} onClick={() => setRole(r)}
            style={{ minHeight: 34, padding: '0 12px', border: 0, background: role === r ? '#fff' : 'transparent', color: role === r ? 'var(--navy)' : '#fff', font: "600 13px 'Inter', sans-serif", cursor: 'pointer' }}>
            {ROLE_LABEL[r]}
          </button>
        ))}
      </div>
      <button type="submit" style={{ minHeight: 34, padding: '0 12px', border: 0, borderRadius: 8, background: 'var(--saffron)', color: 'var(--navy)', font: "600 13px 'Inter', sans-serif", cursor: 'pointer' }}>Save</button>
      <button type="button" onClick={() => setEditing(false)} style={{ minHeight: 34, padding: '0 8px', border: 0, background: 'transparent', color: 'var(--on-navy)', font: "500 13px 'Inter', sans-serif", cursor: 'pointer' }}>Cancel</button>
    </form>
  )
}
