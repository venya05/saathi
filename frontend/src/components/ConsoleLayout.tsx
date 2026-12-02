import { Outlet } from 'react-router-dom'
import Header from './Header'

export default function ConsoleLayout() {
  return (
    <div style={{ minHeight: '100vh', background: 'var(--bg)' }}>
      <Header />
      <Outlet />
    </div>
  )
}
