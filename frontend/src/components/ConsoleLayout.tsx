import { Outlet } from 'react-router-dom'
import Header from './Header'
import Footer from './Footer'

export default function ConsoleLayout() {
  return (
    <div style={{ minHeight: '100vh', background: 'var(--bg)', display: 'flex', flexDirection: 'column' }}>
      <Header />
      <div style={{ flex: 1 }}><Outlet /></div>
      <Footer />
    </div>
  )
}
