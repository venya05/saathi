import { NavLink } from 'react-router-dom'
import IdentityPicker from './IdentityPicker'
import ResetDemo from './ResetDemo'

const NAV = [
  ['/console', 'Live calls'],
  ['/copilot', 'Copilot'],
  ['/calls', 'Call history'],
  ['/dashboard', 'Dashboard'],
  ['/insights', 'Insights'],
  ['/settings', 'Settings'],
  ['/sops', 'SOPs'],
  ['/testlab', 'Test Call Lab'],
] as const

export default function Header() {
  return (
    <header style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: '12px 28px', padding: '14px 32px', background: 'var(--navy)', color: '#fff' }}>
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 10 }}>
        <span style={{ fontFamily: 'var(--font-head)', fontSize: 22, fontWeight: 700 }}>Saathi</span>
        <span style={{ fontSize: 13, color: 'var(--on-navy)' }}>NutriPunch support</span>
      </div>
      <nav aria-label="Main" style={{ display: 'flex', flexWrap: 'wrap', gap: '4px 22px', fontSize: 14, fontWeight: 500 }}>
        {NAV.map(([to, label]) => (
          <NavLink key={to} to={to} style={({ isActive }) => ({
            color: isActive ? '#fff' : 'var(--on-navy-2)', textDecoration: 'none', padding: '8px 0',
            borderBottom: isActive ? '2px solid var(--saffron)' : '2px solid transparent',
          })}>{label}</NavLink>
        ))}
      </nav>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
        <ResetDemo />
        <IdentityPicker />
      </div>
    </header>
  )
}
