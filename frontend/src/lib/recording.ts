// Call recordings (docs/API.md "Call history", 6 Dec): GET /api/calls/{id}/recording gives a 10-minute signed URL
// (OGG/Opus, mono). One <audio> per player; the URL is fetched fresh each time the player opens and again if it
// expired mid-listen. offset_ms on turns / tool calls / events is the position in the recording.
import { useCallback, useEffect, useRef, useState } from 'react'
import { api, ApiError } from './ws'

export type RecState = 'idle' | 'loading' | 'ready' | 'none' | 'error'
export const RATES = [1, 1.5, 2] as const

export type Recording = {
  state: RecState; error: string | null
  t: number; duration: number; playing: boolean; rate: number
  open: (autoplay?: boolean) => Promise<void>
  toggle: () => void
  /** Jump to ms in the recording (opens it first if needed) and play. */
  seek: (ms: number) => void
  setRate: (r: number) => void
}

export function useRecording(callId: string | null | undefined, knownNone?: boolean): Recording {
  const audio = useRef<HTMLAudioElement | null>(null)
  const [state, setState] = useState<RecState>(knownNone ? 'none' : 'idle')
  const [error, setError] = useState<string | null>(null)
  const [t, setT] = useState(0)
  const [duration, setDuration] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [rate, setRateState] = useState(1)
  const pendingSeek = useRef<number | null>(null)
  const refetched = useRef(false)
  const idRef = useRef(callId)

  // A different call (or we learn it has no recording): start over. Reset during render, not in an effect.
  const key = `${callId ?? ''}|${knownNone ? 1 : 0}`
  const [shownKey, setShownKey] = useState(key)
  if (shownKey !== key) {
    setShownKey(key)
    setState(knownNone ? 'none' : 'idle'); setError(null); setT(0); setDuration(0); setPlaying(false)
  }
  // ...and drop the old audio element.
  useEffect(() => {
    idRef.current = callId
    pendingSeek.current = null; refetched.current = false
    return () => { const a = audio.current; if (a) { a.pause(); a.removeAttribute('src'); a.load() } audio.current = null }
  }, [callId, knownNone])

  const element = useCallback((): HTMLAudioElement => {
    if (audio.current) return audio.current
    const a = new Audio()
    a.preload = 'metadata'
    a.ontimeupdate = () => setT(a.currentTime * 1000)
    a.onloadedmetadata = () => {
      if (Number.isFinite(a.duration)) setDuration(a.duration * 1000)
      if (pendingSeek.current != null) { a.currentTime = pendingSeek.current / 1000; pendingSeek.current = null; void a.play().catch(() => {}) }
    }
    // OGG from a signed URL often reports Infinity until fully read; take the real length once known.
    a.ondurationchange = () => { if (Number.isFinite(a.duration)) setDuration(a.duration * 1000) }
    a.onplay = () => setPlaying(true)
    a.onpause = () => setPlaying(false)
    a.onended = () => setPlaying(false)
    a.onerror = () => {
      // Most likely the signed URL expired (10 min): get a new one once and carry on from the same spot.
      if (!refetched.current && idRef.current) {
        refetched.current = true
        pendingSeek.current = a.currentTime * 1000
        void fetchUrl(idRef.current).then((u) => { if (u) { a.src = u; a.load() } })
      } else { setState('error'); setError('The recording could not be played.') }
    }
    audio.current = a
    return a
  }, [])

  async function fetchUrl(id: string): Promise<string | null> {
    try {
      const r = await api<{ url: string }>(`/api/calls/${encodeURIComponent(id)}/recording`)
      return r.url
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) setState('none')
      else { setState('error'); setError((e as Error).message) }
      return null
    }
  }

  const open = useCallback(async (autoplay = true) => {
    if (!callId || state === 'none') return
    if (state === 'ready') { if (autoplay) void element().play().catch(() => {}); return }
    setState('loading'); setError(null)
    const url = await fetchUrl(callId)
    if (!url || idRef.current !== callId) return
    const a = element()
    a.src = url
    a.playbackRate = rate
    setState('ready')
    if (autoplay && pendingSeek.current == null) void a.play().catch(() => {})
    else a.load()
  }, [callId, state, rate, element])

  const toggle = useCallback(() => {
    const a = audio.current
    if (!a || state !== 'ready') { void open(true); return }
    if (a.paused) void a.play().catch(() => {}); else a.pause()
  }, [state, open])

  const seek = useCallback((ms: number) => {
    const a = audio.current
    if (a && state === 'ready' && a.readyState >= 1) { a.currentTime = ms / 1000; setT(ms); void a.play().catch(() => {}); return }
    pendingSeek.current = ms
    void open(false)
  }, [state, open])

  const setRate = useCallback((r: number) => { setRateState(r); if (audio.current) audio.current.playbackRate = r }, [])

  return { state, error, t, duration, playing, rate, open, toggle, seek, setRate }
}

/** The item playing now: the last one whose offset_ms is at or before the playhead. */
export function playingKey<T>(items: T[], offset: (i: T) => number | null | undefined, key: (i: T) => string, rec: Recording): string | null {
  if (rec.state !== 'ready' || (!rec.playing && rec.t === 0)) return null
  let best: string | null = null
  let bestAt = -1
  for (const i of items) {
    const o = offset(i)
    if (o != null && o <= rec.t + 150 && o >= bestAt) { best = key(i); bestAt = o }
  }
  return best
}
