// Customer call page. Ports design/mockups/Customer.dc.html (390×844 phone) and runs the live call:
// mic -> /ws/call (PCM16 16 kHz) -> Gemini Live -> 24 kHz playback, captions, barge-in.
import Footer from '../components/Footer'
import { useEffect, useRef, useState } from 'react'
import { MicCapture, Player, type NoiseFilterState } from '../lib/audio'
import { setNoiseFilter, useNoiseFilter } from '../lib/noise'
import { requestCode } from '../lib/access'
import { api, wsUrl, WS_ACCESS_CODE, type CallServerMsg } from '../lib/ws'
import { announceSandboxRun } from '../lib/sandbox'
import type { TestRun } from './TestLab'

type Phase = 'idle' | 'connecting' | 'live' | 'ended'
type Caption = { turn_id: string; text: string; seq: number }
type DemoCaller = { phone: string; name: string; lang: string }

const LANG_LABEL: Record<string, string> = {
  hinglish: 'Hinglish', hindi: 'Hindi', 'tamil-english': 'Tamil-English', tamil: 'Tamil', telugu: 'Telugu',
  marathi: 'Marathi', bengali: 'Bengali', english: 'English',
}
const BAR_SHAPE = [10, 22, 14, 28, 18, 8, 20] // mockup bar heights (px), scaled by live level
const DUCK_LEVEL = 0.06 // mic RMS that counts as the caller talking over Saathi
const DUCK_RELEASE_MS = 700

const S = {
  page: { minHeight: '100vh', background: '#0F1A3D', display: 'flex', flexDirection: 'column', justifyContent: 'center', alignItems: 'center' } as const,
  phone: {
    width: '100%', maxWidth: 390, height: '100vh', maxHeight: 844, boxSizing: 'border-box', background: 'var(--navy)',
    color: '#fff', display: 'flex', flexDirection: 'column', padding: '28px 22px 24px', gap: 18, overflowY: 'auto',
  } as const,
  card: { background: 'var(--navy-2)', borderRadius: 16, padding: 14, display: 'flex', flexDirection: 'column', gap: 10 } as const,
  btn: { minHeight: 52, borderRadius: 14, color: '#fff', font: "600 15px 'Inter', sans-serif" } as const,
}

function openSocket(path: string): WebSocket {
  const sock = new WebSocket(wsUrl(path))
  sock.binaryType = 'arraybuffer'
  return sock
}

/** Take over a socket (fresh or pre-warmed) for the live call. */
function bind(sock: WebSocket, onAudio: (b: ArrayBuffer) => void, onMsg: (m: CallServerMsg) => void,
  onClose: (e: CloseEvent) => void, onError: () => void) {
  sock.onmessage = (e) => {
    if (e.data instanceof ArrayBuffer) onAudio(e.data)
    else onMsg(JSON.parse(e.data) as CallServerMsg)
  }
  sock.onclose = onClose
  sock.onerror = onError
}

/** Sandbox ("Call Saathi yourself"): /call?sandbox=1&customer_id=c01[&sop_area=..&sop_version=..]. Fixed for the page. */
const SB = (() => {
  const q = new URLSearchParams(window.location.search)
  if (q.get('sandbox') !== '1' || !q.get('customer_id')) return null
  return { customer_id: q.get('customer_id')!, name: q.get('name') ?? '', area: q.get('sop_area'), version: q.get('sop_version') }
})()

/** /ws/call query: the caller's phone, or the sandbox customer + SOP version. */
function callQuery(phone: string): string {
  if (!SB) return `phone=${encodeURIComponent(phone)}`
  const q = new URLSearchParams({ sandbox: '1', customer_id: SB.customer_id })
  if (SB.area) q.set('sop_area', SB.area)
  if (SB.area && SB.version) q.set('sop_version', SB.version)
  return q.toString()
}

function mmss(s: number) {
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(Math.floor(s % 60)).padStart(2, '0')}`
}

export default function Customer() {
  const [phase, setPhase] = useState<Phase>('idle')
  const filterWanted = useNoiseFilter()
  const [filterLive, setFilterLive] = useState<NoiseFilterState | null>(null)   // what this call's mic actually uses
  const [callers, setCallers] = useState<DemoCaller[]>([])
  const [phone, setPhone] = useState(() => new URLSearchParams(window.location.search).get('phone') ?? '+919800000210')
  const [lang, setLang] = useState('hinglish')
  const [langName, setLangName] = useState<string | null>(null)  // label the server sends with `language`
  const [warmGen, setWarmGen] = useState(0)  // bump to pre-warm again (e.g. after the access code is entered)
  const [elapsed, setElapsed] = useState(0)
  const [you, setYou] = useState<Caption | null>(null)
  const [saathi, setSaathi] = useState<Caption | null>(null)
  const [followup, setFollowup] = useState<{ text: string; ts: number } | null>(null)
  const [speaking, setSpeaking] = useState(false)
  const [status, setStatus] = useState<'ai' | 'checking' | 'human'>('ai')
  const [level, setLevel] = useState(0)
  const [latency, setLatency] = useState<number | null>(null)
  // Opening line has no server latency (no caller speech before it); show tap -> first audio byte instead.
  const [answered, setAnswered] = useState<number | null>(null)
  const tapAt = useRef(0)
  const accessRefused = useRef('')
  const [error, setError] = useState<string | null>(null)
  const [endReason, setEndReason] = useState<string | null>(null)
  const [sbRun, setSbRun] = useState<{ run_id: string; r: TestRun | null } | null>(null)  // sandbox: this call's scorecard

  const ws = useRef<WebSocket | null>(null)
  const mic = useRef<MicCapture | null>(null)
  const player = useRef<Player | null>(null)
  const seq = useRef(0)
  const startedAt = useRef(0)
  const duckTimer = useRef<number | undefined>(undefined)
  const ducked = useRef(false)
  // Pre-warmed socket: backend has already loaded the caller and connected Gemini Live.
  const warm = useRef<{ sock: WebSocket; phone: string; ready: boolean } | null>(null)

  useEffect(() => {
    api<DemoCaller[]>('/api/customers/demo').then(setCallers).catch(() => setCallers([]))
  }, [])

  useEffect(() => {
    if (phase !== 'live') return
    const id = window.setInterval(() => setElapsed((Date.now() - startedAt.current) / 1000), 500)
    return () => window.clearInterval(id)
  }, [phase])

  // Sandbox: after hanging up, poll the Test Call Lab run until it is scored.
  const sbRunId = sbRun?.run_id
  useEffect(() => {
    if (phase !== 'ended' || !sbRunId) return
    let alive = true
    let t: number | undefined
    const tick = async () => {
      try {
        const r = await api<TestRun>(`/api/testlab/runs/${sbRunId}`)
        if (!alive) return
        setSbRun({ run_id: sbRunId, r })
        if (r.status === 'running' || r.status === 'queued') t = window.setTimeout(tick, 2000)
      } catch { if (alive) t = window.setTimeout(tick, 4000) }
    }
    void tick()
    return () => { alive = false; window.clearTimeout(t) }
  }, [phase, sbRunId])

  useEffect(() => () => teardown(), []) // eslint-disable-line react-hooks/exhaustive-deps

  // Pre-warm whenever we're between calls: on load, on caller change, after a call ends.
  useEffect(() => {
    if (phase !== 'idle' && phase !== 'ended') return
    const t = window.setTimeout(() => {
      const sock = openSocket(`/ws/call?prewarm=1&${callQuery(phone)}`)
      const w = { sock, phone, ready: false }
      warm.current = w
      let refused = ''
      sock.onmessage = (e) => {
        if (typeof e.data !== 'string') return
        const m = JSON.parse(e.data) as CallServerMsg
        if (m.type === 'ready') w.ready = true
        else if (m.type === 'error' && m.code === 'access_code') refused = m.message
        else if (m.type === 'error' && m.code === 'daily_limit') setError(m.message)
      }
      sock.onclose = (e) => {
        if (warm.current === w) warm.current = null
        // Deployed backend without (or with a wrong) demo access code: ask once, then pre-warm again.
        if (e.code === WS_ACCESS_CODE) void requestCode(refused).then((c) => { if (c) setWarmGen((g) => g + 1) })
      }
    }, 250)
    return () => {
      window.clearTimeout(t)
      const w = warm.current
      if (w && w.sock !== ws.current) { w.sock.close(); warm.current = null }
    }
  }, [phone, phase, warmGen])

  function teardown() {
    mic.current?.stop(); mic.current = null
    player.current?.stop(); player.current = null
    if (ws.current && ws.current.readyState <= WebSocket.OPEN) ws.current.close()
    ws.current = null
    window.clearTimeout(duckTimer.current)
  }

  function onServer(m: CallServerMsg) {
    switch (m.type) {
      case 'call_started':
        startedAt.current = Date.now(); setPhase('live')
        if (m.run_id) {
          setSbRun({ run_id: m.run_id, r: null })
          announceSandboxRun({ run_id: m.run_id, area: SB?.area, version: SB?.version ? Number(SB.version) : null, customer: SB?.name || m.customer.first_name, at: Date.now() })
          try { localStorage.setItem('saathi.testlab.last_run', m.run_id) } catch { /* private mode */ }
        }
        break
      case 'language':
        setLang(m.lang); setLangName(m.label || null); break
      case 'caption': {
        const c = { turn_id: m.turn_id, text: m.text, seq: ++seq.current }
        if (m.role === 'customer') setYou(c)
        else setSaathi(c)
        break
      }
      case 'interrupted':
        player.current?.flush(); ducked.current = false; break
      case 'turn_complete':
        if (m.latency_ms != null) setLatency(m.latency_ms); break
      case 'followup':
        setFollowup({ text: m.text, ts: m.ts }); break
      case 'status':
        setStatus(m.state); break
      case 'call_ended':
        setEndReason(m.reason); setPhase('ended'); teardown(); break
      case 'error':
        if (m.code !== 'access_code') setError(m.message)  // daily_limit etc.: shown as the server words it
        else accessRefused.current = m.message
        break
      case 'ready':
        break
    }
  }

  async function startCall() {
    // The mic (getUserMedia) and AudioWorklet exist only on secure pages: https://, or http://localhost in dev.
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      setError('The microphone needs a secure page. Open this site over https:// (or http://localhost in dev).')
      return
    }
    // Claim the pre-warmed socket before any state change: the phase change below re-runs the
    // pre-warm effect, whose cleanup closes any warm socket still sitting in warm.current.
    const w = warm.current
    warm.current = null
    setSbRun(null); setError(null); setYou(null); setSaathi(null); setFollowup(null); setLatency(null); setAnswered(null); setEndReason(null)
    tapAt.current = performance.now()
    setElapsed(0); setStatus('ai'); setPhase('connecting'); setFilterLive(null)
    try {
      // Both AudioContexts are created synchronously here, inside the click (autoplay policy).
      const p = new Player()
      const m = new MicCapture()
      mic.current = m
      await p.start()
      p.onPlaying = setSpeaking
      p.onLevel = (v) => { if (p.playing) setLevel(v * 4) }
      player.current = p

      // Use the pre-warmed socket if it's ready; otherwise connect the normal way.
      const usingWarm = !!w && w.ready && w.phone === phone && w.sock.readyState === WebSocket.OPEN
      if (!usingWarm) w?.sock.close()
      const sock = usingWarm ? w!.sock : openSocket(`/ws/call?${callQuery(phone)}`)
      ws.current = sock
      bind(sock, (b) => { if (tapAt.current) { setAnswered(Math.round(performance.now() - tapAt.current)); tapAt.current = 0 } player.current?.push(b) }, onServer,
        (e) => {
          teardown()
          if (e.code === WS_ACCESS_CODE) {
            // No call happened: back to the start, ask for the code, then the caller taps Call again.
            setPhase('idle')
            void requestCode(accessRefused.current).then((c) => setError(c ? 'Access code saved. Tap “Call NutriPunch” again.' : 'This call needs the demo access code.'))
          } else setPhase((ph) => (ph === 'ended' ? ph : 'ended'))
        },
        () => setError('Could not reach Saathi. The backend may be offline.'))
      if (usingWarm) sock.send(JSON.stringify({ type: 'start' }))
      else await new Promise<void>((res, rej) => { sock.onopen = () => res(); setTimeout(() => rej(new Error('timeout')), 8000) })

      await m.start(
        (pcm) => { if (sock.readyState === WebSocket.OPEN) sock.send(pcm) },
        (rms) => {
          const pl = player.current
          if (!pl?.playing) setLevel(rms * 6)
          // Local barge-in: duck Saathi the instant the caller talks over her; the server's
          // "interrupted" then flushes the queue. Restore if it was just a cough.
          if (pl?.playing && rms > DUCK_LEVEL) {
            if (!ducked.current) { pl.setGain(0.2); ducked.current = true }
            window.clearTimeout(duckTimer.current)
            duckTimer.current = window.setTimeout(() => { pl.setGain(1); ducked.current = false }, DUCK_RELEASE_MS)
          }
        },
      )
      setFilterLive(m.filter)
    } catch (e) {
      setError(e instanceof Error && e.name === 'NotAllowedError' ? 'Microphone permission is needed for the call.' : String(e))
      setPhase('idle'); teardown()
    }
  }

  function endCall() {
    if (ws.current?.readyState === WebSocket.OPEN) ws.current.send(JSON.stringify({ type: 'end' }))
    setEndReason('caller_hangup'); setPhase('ended'); teardown()
  }

  function talkToPerson() {
    if (ws.current?.readyState === WebSocket.OPEN) ws.current.send(JSON.stringify({ type: 'request_human' }))
  }

  const live = phase === 'live'
  const langLabel = langName ?? LANG_LABEL[lang] ?? lang
  const statusText =
    phase === 'connecting' ? 'Connecting to Saathi…'
      : status === 'human' ? 'Connecting you to a teammate…'
      : status === 'checking' ? 'Saathi is checking with the team…'
      : speaking ? `Saathi is speaking · ${langLabel}`
      : `Saathi is listening · ${langLabel}`
  const lvl = Math.min(1, level)
  const captions = [you && { who: 'You', ...you }, saathi && { who: 'Saathi', ...saathi }]
    .filter(Boolean).sort((a, b) => a!.seq - b!.seq) as (Caption & { who: string })[]

  return (
    <div style={S.page}>
      <div style={S.phone}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <div style={{ fontFamily: 'var(--font-head)', fontSize: 20, fontWeight: 700 }}>NutriPunch Help</div>
            <div style={{ fontSize: 13, color: 'var(--on-navy)' }}>Talking to Saathi, AI assistant</div>
          </div>
          <span style={{ fontSize: 12, fontWeight: 600, background: 'var(--navy-2)', borderRadius: 999, padding: '5px 10px' }}>
            {live || phase === 'ended' ? mmss(elapsed) : '00:00'}
          </span>
        </div>

        {SB && (
          <div role="note" style={{ background: 'var(--saffron)', color: 'var(--navy)', borderRadius: 12, padding: '10px 12px', fontSize: 13, lineHeight: 1.4 }}>
            <strong>Sandbox: nothing real changes.</strong>
            <div>Test call as {SB.name || 'a demo customer'}{SB.area ? ` · ${SB.area.replace(/_/g, ' ')} SOP ${SB.version ? `Draft v${SB.version}` : '(live)'}` : ' · live SOPs'}. Scored when you hang up.</div>
          </div>
        )}

        <NoiseFilterPill wanted={filterWanted} live={live || phase === 'connecting' ? filterLive : null} />

        <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 14, padding: '18px 0 6px' }}>
          <div style={{ width: 136, height: 136, borderRadius: '50%', background: 'var(--navy-2)', display: 'flex', alignItems: 'center', justifyContent: 'center',
            boxShadow: live ? `0 0 0 ${Math.round(lvl * 14)}px rgba(242,162,92,0.18)` : 'none', transition: 'box-shadow 120ms linear' }}>
            <div style={{ width: 96, height: 96, borderRadius: '50%', background: 'var(--saffron)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
              <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="#1B2A5C" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0" /><path d="M12 18v3" />
              </svg>
            </div>
          </div>
          <div style={{ display: 'flex', alignItems: 'flex-end', gap: 4, height: 28 }} aria-hidden="true">
            {BAR_SHAPE.map((h, i) => (
              <span key={i} style={{ width: 5, borderRadius: 3, background: 'var(--saffron)', transition: 'height 90ms linear',
                height: live ? Math.max(4, Math.round(h * (0.25 + lvl * 0.9))) : 4 }} />
            ))}
          </div>
          <div style={{ fontSize: 14, color: 'var(--on-navy-2)' }} aria-live="polite">
            {phase === 'idle' ? 'Tap “Call NutriPunch” to start' : phase === 'ended' ? 'Call ended' : statusText}
          </div>
          {live && (latency != null || answered != null) && (
            <div style={{ fontSize: 12, color: 'var(--on-navy)' }}>{latency != null ? `Last reply in ${latency} ms` : `Answered in ${answered} ms`}</div>
          )}
        </div>

        {phase === 'idle' || (phase === 'ended' && !captions.length) ? (
          <div style={S.card}>
            <label htmlFor="caller" style={{ fontSize: 12, color: 'var(--on-navy)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>Demo caller (fictional)</label>
            <select id="caller" value={phone} onChange={(e) => setPhone(e.target.value)} disabled={!!SB}
              style={{ minHeight: 44, borderRadius: 10, border: '1px solid #5A6C9E', background: 'var(--navy)', color: '#fff', font: "500 15px 'Inter', sans-serif", padding: '0 10px' }}>
              {(callers.length ? callers : [{ phone: '+919800000210', name: 'Ramesh Kumar', lang: 'hinglish' }]).map((c) => (
                <option key={c.phone} value={c.phone}>{c.name} · {LANG_LABEL[c.lang] ?? c.lang}</option>
              ))}
            </select>
          </div>
        ) : (
          <div style={S.card} aria-live="polite">
            <div style={{ fontSize: 12, color: 'var(--on-navy)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>Live captions</div>
            {captions.length === 0 && <div style={{ fontSize: 14, color: 'var(--on-navy)' }}>…</div>}
            {captions.map((c) => (
              <div key={c.who} style={{ fontSize: 14 }}>
                <strong style={{ color: c.who === 'You' ? 'var(--saffron)' : '#fff' }}>{c.who}:</strong> {c.text}
              </div>
            ))}
          </div>
        )}

        {followup && (
          <div style={{ background: '#fff', color: 'var(--ink)', borderRadius: 16, padding: 14 }}>
            <div style={{ fontSize: 12, color: 'var(--muted)' }}>Message from NutriPunch · just now</div>
            <div style={{ fontSize: 14, marginTop: 6 }}>{followup.text}</div>
          </div>
        )}

        {SB && phase === 'ended' && sbRun && <SandboxScore run={sbRun.r} runId={sbRun.run_id} />}

        {error && <div role="alert" style={{ background: '#F8E9EC', color: 'var(--maroon)', borderRadius: 12, padding: 12, fontSize: 14 }}>{error}</div>}
        {phase === 'ended' && endReason === 'time_cap' && (
          <div style={{ fontSize: 13, color: 'var(--on-navy)', textAlign: 'center' }}>Call reached the time limit.</div>
        )}

        <div style={{ marginTop: 'auto', display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div style={{ fontSize: 12, color: 'var(--on-navy)', textAlign: 'center' }}>This call is recorded. Say “agent” anytime to talk to a person.</div>
          {live || phase === 'connecting' ? (
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 12 }}>
              <button type="button" onClick={talkToPerson} disabled={!live} style={{ ...S.btn, border: '1px solid #5A6C9E', background: 'var(--navy)' }}>Talk to a person</button>
              <button type="button" onClick={endCall} style={{ ...S.btn, border: 0, background: 'var(--red)' }}>End call</button>
            </div>
          ) : (
            <button type="button" onClick={startCall} style={{ ...S.btn, border: 0, background: 'var(--green)' }}>
              {phase === 'ended' ? 'Call again' : 'Call NutriPunch'}
            </button>
          )}
        </div>
      </div>
      <Footer dark />
    </div>
  )
}

/** "Noise filter: on". Tap to switch it for the next call; during a call it shows what the mic is really using. */
function NoiseFilterPill({ wanted, live }: { wanted: boolean; live: NoiseFilterState | null }) {
  const inCall = live !== null
  const state: NoiseFilterState = inCall ? live : wanted ? 'on' : 'off'
  const label = state === 'unavailable' ? 'unavailable on this browser' : state
  return (
    <button type="button" disabled={inCall} onClick={() => setNoiseFilter(!wanted)} aria-pressed={wanted}
      title={inCall ? 'RNNoise filter for this call' : `Tap to turn the RNNoise noise filter ${wanted ? 'off' : 'on'} for the next call`}
      style={{ alignSelf: 'flex-start', display: 'inline-flex', alignItems: 'center', gap: 6, marginTop: 10, padding: '4px 10px', border: '1px solid #3A4C80', borderRadius: 999,
        background: 'transparent', color: 'var(--on-navy)', font: "500 12px 'Inter', sans-serif", cursor: inCall ? 'default' : 'pointer' }}>
      <span aria-hidden="true" style={{ width: 7, height: 7, borderRadius: '50%', background: state === 'on' ? '#4CC38A' : state === 'off' ? '#8A93A8' : '#E0A24A' }} />
      Noise filter: {label}
    </button>
  )
}

/** Sandbox call ended: its scorecard (Test Call Lab run, persona "You"), once Gemini Flash has scored it. */
function SandboxScore({ run, runId }: { run: TestRun | null; runId: string }) {
  const r = run?.results[0]
  const scoring = !run || run.status === 'running' || run.status === 'queued' || r?.pass == null
  const checks = r?.checks ?? []
  return (
    <div style={{ background: '#fff', color: 'var(--ink)', borderRadius: 16, padding: 14, display: 'flex', flexDirection: 'column', gap: 6 }}>
      <div style={{ fontSize: 12, color: 'var(--muted)' }}>Your test call</div>
      {scoring ? <div style={{ fontSize: 14 }}>Scoring the call…</div> : (
        <div style={{ fontSize: 15, fontWeight: 700, color: r!.pass ? 'var(--green)' : 'var(--red-2)' }}>
          {r!.pass ? 'Passed' : 'Failed'}{checks.length ? ` · ${checks.filter((c) => c.ok).length} of ${checks.length} checks` : ''}
        </div>
      )}
      <a href={`/testlab?run=${encodeURIComponent(runId)}`} target="_blank" rel="noreferrer" style={{ fontSize: 13, color: 'var(--navy)' }}>See the scorecard in Test Call Lab</a>
    </div>
  )
}
