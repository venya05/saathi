import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import ConsoleLayout from './components/ConsoleLayout'
import BackendBanner from './components/BackendBanner'
import AccessCodePrompt from './components/AccessCodePrompt'
import Customer from './pages/Customer'
import Console from './pages/Console'
import Copilot from './pages/Copilot'
import Settings from './pages/Settings'
import Dashboard from './pages/Dashboard'
import Insights from './pages/Insights'
import TestLab from './pages/TestLab'
import SOPs from './pages/SOPs'
import CallHistory from './pages/CallHistory'

export default function App() {
  return (
    <BrowserRouter>
      <BackendBanner />
      <AccessCodePrompt />
      <Routes>
        <Route path="/" element={<Navigate to="/call" replace />} />
        <Route path="/call" element={<Customer />} />
        <Route element={<ConsoleLayout />}>
          <Route path="/console" element={<Console />} />
          <Route path="/copilot" element={<Copilot />} />
          <Route path="/calls" element={<CallHistory />} />
          <Route path="/dashboard" element={<Dashboard />} />
          <Route path="/insights" element={<Insights />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="/sops" element={<SOPs />} />
          <Route path="/testlab" element={<TestLab />} />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}
