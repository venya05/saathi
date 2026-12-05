// Settings + Integrations. Ports design/mockups/Settings.dc.html.
// Edits are a draft until "Publish changes"; then they apply on Saathi's next tool call (live calls included).
import { useEffect, useState, type CSSProperties } from 'react'
import { Link } from 'react-router-dom'
import { liveOrMock } from '../lib/mock'
import { api, type Mode } from '../lib/ws'
import { mockIntegrations, mockSettings } from '../mocks/settings'

type Row = { key: string; label: string; tool: string; mode: Mode }
type Integration = { connector: string; name: string; connected: boolean; tools: string[]; description?: string }
type Limits = { refund_auto_max_inr: number; otp_required_for: string[]; dispute_words: string[]; human_cost_per_resolved_inr?: number; published_at?: number }
type Settings = { tools: Row[]; limits: Limits; published_at?: number }

const MODES: [Mode, string, string][] = [
  ['auto', 'Auto', '#1E7A47'], ['approval', 'Approval', '#9A4A0E'], ['copilot', 'Copilot', '#8C2232'], ['off', 'Off', '#3A4152'],
]
const BLURB: Record<string, string> = {
  store: 'Order lookup, address change, COD orders',
  subscriptions: 'Skip, pause, swap, add to next box, cancel',
  payments: 'UPI payment links, refunds',
  shipping: 'Tracking, returns, pickup slots',
  messaging: 'WhatsApp, SMS, email: whatever the customer uses',
  helpdesk: 'Tickets are created inside Saathi',
}
// Honesty labels: the prototype's connectors write to a demo store; these are the apps they stand in for.
const IN_PRODUCTION: Record<string, string> = {
  store: 'Shopify / WooCommerce',
  subscriptions: 'Recharge / Appstle',
  payments: 'Razorpay / Cashfree (UPI, COD links)',
  shipping: 'Shiprocket / Delhivery',
  messaging: 'WhatsApp Business, SMS (DLT), email',
  // helpdesk is "Tickets (built in)" since 6 Dec: real, inside Saathi; an outside helpdesk is only an optional sync.
  helpdesk: 'Optional: sync to Zendesk / Freshdesk',
}
const OTP_LABEL: Record<string, string> = { refund_order: 'Refunds', cancel_subscription: 'Cancellations', update_address: 'Address changes' }

const card: CSSProperties = { background: '#fff', border: '1px solid var(--line)', borderRadius: 14, padding: 16 }
const h2: CSSProperties = { margin: 0, fontSize: 18 }
function Num({ n }: { n: number }) {
  return <span style={{ color: 'var(--saffron-ink)' }}>{n}</span>
}
const inr = (n: number) => '₹' + n.toLocaleString('en-IN')

export default function Settings() {
  const [saved, setSaved] = useState<{ settings: Settings; integrations: Integration[] } | null>(null)
  const [modes, setModes] = useState<Record<string, Mode>>({})
  const [connected, setConnected] = useState<Record<string, boolean>>({})
  const [limitText, setLimitText] = useState('')
  const [humanText, setHumanText] = useState('')   // dashboard assumption, not a safety limit
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [customNote, setCustomNote] = useState(false)
  const [reload, setReload] = useState(0)
  const [sample, setSample] = useState(false)   // backend down + mocks on: edits stay in this tab

  useEffect(() => {
    let alive = true
    Promise.all([liveOrMock<Settings>('/api/settings', mockSettings), liveOrMock<Integration[]>('/api/integrations', mockIntegrations)])
      .then(([{ data: settings, sample: s1 }, { data: integrations, sample: s2 }]) => {
        if (!alive) return
        setSample(s1 || s2)
        setSaved({ settings, integrations })
        setModes(Object.fromEntries(settings.tools.map((r) => [r.key, r.mode])))
        setConnected(Object.fromEntries(integrations.map((i) => [i.connector, i.connected])))
        setLimitText(String(settings.limits.refund_auto_max_inr))
        setHumanText(settings.limits.human_cost_per_resolved_inr != null ? String(Math.round(settings.limits.human_cost_per_resolved_inr)) : '')
      })
      .catch((e: Error) => alive && setMsg({ ok: false, text: `Could not load settings: ${e.message}` }))
    return () => { alive = false }
  }, [reload])

  if (!saved) {
    return <main style={{ maxWidth: 1280, margin: '0 auto', padding: '28px 24px', color: 'var(--muted)' }}>{msg?.text ?? 'Loading settings…'}</main>
  }

  const { settings, integrations } = saved
  const toolConnector = new Map(integrations.flatMap((i) => i.tools.map((t) => [t, i.connector] as const)))
  const limit = Number(limitText.replace(/[^\d]/g, ''))
  const limitValid = limitText.trim() !== '' && Number.isFinite(limit) && limit >= 0 && limit <= 100000
  const modeChanges = settings.tools.filter((r) => modes[r.key] !== r.mode)
  const connChanges = integrations.filter((i) => connected[i.connector] !== i.connected)
  const limitChanged = limitValid && limit !== settings.limits.refund_auto_max_inr
  const human = Number(humanText)
  const humanShown = settings.limits.human_cost_per_resolved_inr != null   // older backends don't send it: hide the field
  const humanValid = !humanShown || (humanText.trim() !== '' && Number.isFinite(human) && human >= 0 && human <= 10000)
  const humanChanged = humanShown && humanValid && human !== Math.round(settings.limits.human_cost_per_resolved_inr!)
  const limitBody = { ...(limitChanged ? { refund_auto_max_inr: limit } : {}), ...(humanChanged ? { human_cost_per_resolved_inr: human } : {}) }
  const changes = modeChanges.length + connChanges.length + (limitChanged ? 1 : 0) + (humanChanged ? 1 : 0)

  async function publish() {
    if (!limitValid) { setMsg({ ok: false, text: 'Enter a refund limit between ₹0 and ₹1,00,000.' }); return }
    if (!humanValid) { setMsg({ ok: false, text: 'Enter a human cost per resolved call between ₹0 and ₹10,000.' }); return }
    setBusy(true); setMsg(null)
    if (sample) {
      // No backend: apply in this tab only, so the demo flow still shows modes changing.
      setSaved({
        settings: { ...settings, tools: settings.tools.map((r) => ({ ...r, mode: modes[r.key] })), limits: { ...settings.limits, ...limitBody }, published_at: Date.now() },
        integrations: integrations.map((i) => ({ ...i, connected: connected[i.connector] })),
      })
      setMsg({ ok: true, text: `Published ${changes} change${changes === 1 ? '' : 's'} (sample data: the backend is not running).` })
      setBusy(false)
      return
    }
    try {
      await Promise.all([
        ...modeChanges.map((r) => api(`/api/settings/tools/${r.key}`, { method: 'PUT', body: JSON.stringify({ mode: modes[r.key] }) })),
        ...connChanges.map((i) => api(`/api/integrations/${i.connector}`, { method: 'PUT', body: JSON.stringify({ connected: connected[i.connector] }) })),
        ...(limitChanged || humanChanged ? [api('/api/settings/limits', { method: 'PUT', body: JSON.stringify(limitBody) })] : []),
      ])
      await api('/api/settings/publish', { method: 'POST' })
      setMsg({ ok: true, text: `Published ${changes} change${changes === 1 ? '' : 's'}. Saathi uses them from the next action, on live calls too.` })
      setReload((n) => n + 1)
    } catch (e) {
      setMsg({ ok: false, text: `Publish failed: ${(e as Error).message}` })
    } finally {
      setBusy(false)
    }
  }

  const published = settings.published_at ?? settings.limits.published_at
  return (
    <main style={{ maxWidth: 1280, margin: '0 auto', padding: '28px 24px', display: 'flex', flexDirection: 'column', gap: 28 }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'flex-end', gap: 12 }}>
        <div>
          <h1 style={{ margin: 0, fontFamily: 'var(--font-head)', fontSize: 28 }}>Your apps, your rules</h1>
          <p style={{ margin: '6px 0 0', fontSize: 15, color: 'var(--muted)' }}>Connect your apps, then choose what Saathi may do on its own.</p>
        </div>
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
          {sample && <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--saffron-ink-2)', background: 'var(--tint-saffron)', borderRadius: 999, padding: '5px 12px' }}>Sample data</span>}
          <span role="status" style={{ fontSize: 13, color: changes ? 'var(--saffron-ink-2)' : 'var(--muted)' }}>
            {changes ? `${changes} unpublished change${changes === 1 ? '' : 's'}` : published ? `Published ${new Date(published).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}` : 'All changes published'}
          </span>
          <Link to="/testlab" style={{ display: 'inline-flex', alignItems: 'center', minHeight: 44, padding: '0 18px', border: '1px solid var(--navy)', borderRadius: 10, color: 'var(--navy)', fontWeight: 600, fontSize: 14, textDecoration: 'none' }}>Test changes first</Link>
          <button type="button" onClick={publish} disabled={busy || changes === 0} style={{ minHeight: 44, padding: '0 18px', border: 0, borderRadius: 10, background: 'var(--navy)', color: '#fff', font: "600 14px 'Inter', sans-serif" }}>
            {busy ? 'Publishing…' : 'Publish changes'}
          </button>
        </div>
      </div>
      {msg && <div role={msg.ok ? 'status' : 'alert'} style={{ fontSize: 14, borderRadius: 10, padding: '10px 14px', color: msg.ok ? 'var(--green)' : 'var(--red-2)', background: msg.ok ? 'var(--tint-green)' : 'var(--tint-maroon)' }}>{msg.text}</div>}

      <section aria-labelledby="int-h" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <h2 id="int-h" style={h2}><Num n={1} />  Connected apps</h2>
        <p style={{ margin: 0, fontSize: 13, color: 'var(--muted)' }}>Prototype: connectors write to a demo store with fictional data. Saathi's tools and permission modes stay the same when a real app is connected.</p>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))', gap: 14 }}>
          {integrations.map((i) => {
            const on = connected[i.connector]
            const builtIn = i.connector === 'helpdesk'  // Tickets (built in): real, no demo-store pill
            return (
              <div key={i.connector} style={{ ...card, borderColor: on !== i.connected ? 'var(--saffron)' : 'var(--line)' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                  <strong style={{ fontSize: 15 }}>{i.name}</strong>
                  <button type="button" role="switch" aria-checked={on} aria-label={`${i.name}: ${on ? 'connected' : 'not connected'}`}
                    onClick={() => setConnected({ ...connected, [i.connector]: !on })}
                    style={{ fontSize: 12, fontWeight: 600, border: 0, borderRadius: 999, padding: '3px 10px', color: on ? 'var(--green)' : 'var(--muted)', background: on ? 'var(--tint-green)' : 'var(--tint-grey)' }}>
                    {on ? 'Connected' : 'Not connected'}
                  </button>
                </div>
                {IN_PRODUCTION[i.connector] && <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 2 }}>{builtIn ? '' : 'In production: '}{IN_PRODUCTION[i.connector]}</div>}
                <div style={{ fontSize: 13, color: 'var(--muted)', marginTop: 6 }}>{i.description ?? BLURB[i.connector] ?? i.tools.join(', ')}</div>
                {!builtIn && <span style={{ display: 'inline-block', marginTop: 10, fontSize: 11, fontWeight: 600, color: '#5A6275', background: 'var(--tint-grey)', borderRadius: 999, padding: '2px 8px' }}>Demo store (prototype)</span>}
              </div>
            )
          })}
          <button type="button" onClick={() => setCustomNote(true)} style={{ background: '#fff', border: '1px dashed #9AA1B2', borderRadius: 14, padding: 16, minHeight: 80, color: 'var(--navy)', font: "600 15px 'Inter', sans-serif", textAlign: 'left' }}>
            + Add custom connector
            <div style={{ fontWeight: 400, fontSize: 13, color: 'var(--muted)', marginTop: 6 }}>{customNote ? 'Prototype: the six connectors above write to a demo store. A custom connector would register its API as new Saathi tools.' : 'Any app with an API'}</div>
          </button>
        </div>
      </section>

      <section aria-labelledby="modes-h" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', gap: 10, alignItems: 'baseline' }}>
          <h2 id="modes-h" style={h2}><Num n={2} />  What Saathi may do</h2>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 14, fontSize: 13, color: 'var(--muted)' }}>
            <span><strong style={{ color: '#1E7A47' }}>Auto</strong> AI does it</span>
            <span><strong style={{ color: '#9A4A0E' }}>Approval</strong> a person approves</span>
            <span><strong style={{ color: '#8C2232' }}>Copilot</strong> a person leads, AI helps</span>
            <span><strong style={{ color: '#3A4152' }}>Off</strong> never</span>
          </div>
        </div>
        <div style={{ background: '#fff', border: '1px solid var(--line)', borderRadius: 14, overflowX: 'auto' }}>
          <div style={{ minWidth: 720 }}>
            {settings.tools.map((r) => {
              const conn = toolConnector.get(r.tool)
              const appOff = conn != null && !connected[conn]
              const changed = modes[r.key] !== r.mode
              return (
                <div key={r.key} style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 16, padding: '10px 16px', borderBottom: '1px solid #EEF0F4', background: changed ? '#FFFBF6' : undefined }}>
                  <div style={{ minWidth: 0, opacity: appOff ? 0.55 : 1 }}>
                    <div style={{ fontSize: 14, fontWeight: 600 }}>{r.label}</div>
                    <div style={{ fontSize: 12, color: 'var(--muted)', fontFamily: 'ui-monospace, monospace' }}>
                      {r.tool}{appOff ? ' · app not connected, Saathi cannot use this' : ''}
                    </div>
                  </div>
                  <div role="group" aria-label={r.label} style={{ display: 'flex', gap: 6, flexShrink: 0 }}>
                    {MODES.map(([m, name, color]) => {
                      const on = modes[r.key] === m
                      return (
                        <button key={m} type="button" aria-pressed={on} onClick={() => setModes({ ...modes, [r.key]: m })} style={{
                          minHeight: 36, minWidth: 84, padding: '0 12px', borderRadius: 8, font: '600 13px Inter, sans-serif',
                          border: on ? `1px solid ${color}` : '1px solid #C3CADB', background: on ? color : '#fff', color: on ? '#fff' : '#3A4152',
                        }}>{name}</button>
                      )
                    })}
                  </div>
                </div>
              )
            })}
          </div>
        </div>
      </section>

      <section aria-labelledby="safe-h" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <h2 id="safe-h" style={h2}><Num n={3} />  Safety limits</h2>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))', gap: 14 }}>
          <div style={card}>
            <label htmlFor="limit" style={{ fontSize: 14, fontWeight: 600 }}>Refunds Saathi may do alone, up to</label>
            <input id="limit" type="text" inputMode="numeric" value={limitText ? (limitValid ? inr(limit) : limitText) : ''} placeholder="₹1,500"
              onChange={(e) => setLimitText(e.target.value.replace(/[^\d]/g, ''))} aria-invalid={!limitValid}
              style={{ width: '100%', marginTop: 8, minHeight: 44, border: `1px solid ${limitValid ? '#C3CADB' : 'var(--red-2)'}`, borderRadius: 10, padding: '0 12px', font: "15px 'Inter', sans-serif" }} />
            <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 6 }}>Above this: “Refund above the limit” mode (damaged items: “Damaged-item complaint”).</div>
          </div>
          <div style={{ ...card, fontSize: 14 }}>
            <div style={{ fontWeight: 600 }}>OTP required before</div>
            <div style={{ marginTop: 8, color: '#3A4152' }}>{settings.limits.otp_required_for.map((t) => OTP_LABEL[t] ?? t).join(' · ')}</div>
            <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 6 }}>Caller ID alone is never enough.</div>
          </div>
          <div style={{ ...card, fontSize: 14 }}>
            <div style={{ fontWeight: 600 }}>Hand to a person when</div>
            <div style={{ marginTop: 8, color: '#3A4152' }}>Upset twice · dispute words · no SOP for the request</div>
            <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 6 }}>Dispute words: {settings.limits.dispute_words.join(', ')}</div>
          </div>
          {humanShown && (
            <div style={card}>
              <label htmlFor="human-cost" style={{ fontSize: 14, fontWeight: 600 }}>A person's cost per resolved call</label>
              <input id="human-cost" type="text" inputMode="numeric" value={humanText ? (humanValid ? inr(human) : humanText) : ''} placeholder="₹60"
                onChange={(e) => setHumanText(e.target.value.replace(/[^\d]/g, ''))} aria-invalid={!humanValid}
                style={{ width: '100%', marginTop: 8, minHeight: 44, border: `1px solid ${humanValid ? '#C3CADB' : 'var(--red-2)'}`, borderRadius: 10, padding: '0 12px', font: "15px 'Inter', sans-serif" }} />
              <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 6 }}>Salary and overhead. Used only for the Dashboard's “Saathi vs a person” comparison.</div>
            </div>
          )}
        </div>
      </section>
    </main>
  )
}
