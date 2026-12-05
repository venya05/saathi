import { useSyncExternalStore } from 'react'
import { Outlet } from 'react-router-dom'
import Header from './Header'
import Footer from './Footer'
import { resetGeneration, subscribeReset } from '../lib/reset'

export default function ConsoleLayout() {
  // After "Reset demo" the page remounts, so SOPs / approvals / settings are fetched again.
  const gen = useSyncExternalStore(subscribeReset, resetGeneration)
  return (
    <div style={{ minHeight: '100vh', background: 'var(--bg)', display: 'flex', flexDirection: 'column' }}>
      <Header />
      <div key={gen} style={{ flex: 1 }}><Outlet /></div>
      <Footer />
    </div>
  )
}
