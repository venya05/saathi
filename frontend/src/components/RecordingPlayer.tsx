// "▶ Play recording": timeline (with markers for actions), 1x / 1.5x / 2x, and the retention note.
// Driven by lib/recording.ts so the transcript next to it can seek and highlight.
import { RATES, type Recording } from '../lib/recording'

const fmt = (ms: number) => {
  const s = Math.max(0, Math.floor(ms / 1000))
  return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
}

export type Mark = { ms: number; label: string }

export default function RecordingPlayer({ rec, fallbackDuration, marks = [] }: { rec: Recording; fallbackDuration?: number; marks?: Mark[] }) {
  const note = <div style={{ fontSize: 12, color: 'var(--muted)' }}>Recordings are kept for 30 days.</div>
  const box = { border: '1px solid var(--line)', borderRadius: 12, padding: 12, background: '#fff', display: 'flex', flexDirection: 'column', gap: 8 } as const
  if (rec.state === 'none') return <div style={{ ...box, fontSize: 13, color: 'var(--muted)' }}>No recording for this call.{note}</div>
  if (rec.state === 'idle' || rec.state === 'loading') {
    return (
      <div style={{ ...box, flexDirection: 'row', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
        <button type="button" onClick={() => void rec.open(true)} disabled={rec.state === 'loading'}
          style={{ minHeight: 40, padding: '0 16px', border: 0, borderRadius: 10, background: 'var(--navy)', color: '#fff', font: "600 14px 'Inter', sans-serif", cursor: 'pointer' }}>
          {rec.state === 'loading' ? 'Loading…' : '▶ Play recording'}
        </button>
        <span style={{ fontSize: 12, color: 'var(--muted)' }}>Click any line of the transcript to hear it. Recordings are kept for 30 days.</span>
      </div>
    )
  }
  if (rec.state === 'error') return <div role="alert" style={{ ...box, fontSize: 13, color: 'var(--red-2)' }}>{rec.error ?? 'The recording could not be loaded.'}{note}</div>
  const dur = rec.duration || (fallbackDuration ?? 0) * 1000
  return (
    <div role="group" aria-label="Call recording" style={box}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
        <button type="button" onClick={rec.toggle} aria-label={rec.playing ? 'Pause' : 'Play'}
          style={{ flexShrink: 0, width: 40, height: 40, borderRadius: '50%', border: 0, background: 'var(--navy)', color: '#fff', fontSize: 15, cursor: 'pointer' }}>
          {rec.playing ? '❚❚' : '▶'}
        </button>
        <div style={{ position: 'relative', flex: 1, minWidth: 0 }}>
          <input type="range" aria-label="Position in the recording" min={0} max={Math.max(1, Math.round(dur))} step={100} value={Math.min(Math.round(rec.t), Math.round(dur) || 0)}
            onChange={(e) => rec.seek(Number(e.target.value))} style={{ width: '100%', accentColor: 'var(--navy)' }} />
          {dur > 0 && marks.map((m, i) => (
            <span key={i} title={`${fmt(m.ms)} · ${m.label}`} aria-hidden="true"
              style={{ position: 'absolute', top: -6, left: `${Math.min(100, (100 * m.ms) / dur)}%`, width: 2, height: 8, background: 'var(--saffron-ink-2)', borderRadius: 1, pointerEvents: 'none' }} />
          ))}
        </div>
        <span style={{ flexShrink: 0, fontSize: 12, fontVariantNumeric: 'tabular-nums', color: 'var(--muted)' }}>{fmt(rec.t)} / {dur ? fmt(dur) : '--:--'}</span>
        <div role="group" aria-label="Speed" style={{ flexShrink: 0, display: 'flex', border: '1px solid #C3CADB', borderRadius: 8, overflow: 'hidden' }}>
          {RATES.map((r) => (
            <button key={r} type="button" aria-pressed={rec.rate === r} onClick={() => rec.setRate(r)}
              style={{ minHeight: 30, padding: '0 8px', border: 0, background: rec.rate === r ? 'var(--navy)' : '#fff', color: rec.rate === r ? '#fff' : 'var(--navy)', font: "600 12px 'Inter', sans-serif", cursor: 'pointer' }}>{r}x</button>
          ))}
        </div>
      </div>
      {note}
    </div>
  )
}
