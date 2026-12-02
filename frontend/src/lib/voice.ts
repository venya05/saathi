// Console voice: record a voice whisper (≤ 30 s), and stream your voice to the caller after Take over
// (docs/API.md §2 "Take over + Whisper"). Both use the mic as PCM16 mono 16 kHz (MicCapture, 40 ms frames).
import { useCallback, useEffect, useRef, useState } from 'react'
import { concatPcm, MicCapture, toBase64 } from './audio'
import type { ConsoleClientMsg } from './ws'

export const MIC_RATE = 16000
export const WHISPER_MAX_S = 30
const FRAME_S = 0.04

function micError(e: unknown): string {
  if (e instanceof Error && e.name === 'NotAllowedError') return 'Microphone permission is needed.'
  if (!window.isSecureContext) return 'The microphone needs a secure (https://) page.'
  return 'Could not start the microphone.'
}

type Rec = { mic: MicCapture; chunks: ArrayBuffer[]; done?: (pcm: ArrayBuffer | null) => void }

/** Record a short clip. start() from a click; stop() resolves with the PCM (or null if nothing was recorded). */
export function useRecorder() {
  const [seconds, setSeconds] = useState<number | null>(null)   // null = not recording
  const [error, setError] = useState<string | null>(null)
  const rec = useRef<Rec | null>(null)

  const finish = useCallback(() => {
    const r = rec.current
    rec.current = null
    setSeconds(null)
    if (!r) return
    r.mic.stop()
    r.done?.(r.chunks.length ? concatPcm(r.chunks) : null)
  }, [])

  /** Resolves when recording stops (stop() or the 30 s limit) with the recorded PCM16 16 kHz. */
  const start = useCallback((): Promise<ArrayBuffer | null> => {
    if (rec.current) return Promise.resolve(null)
    setError(null)
    const mic = new MicCapture()   // inside the click: the AudioContext may start
    const r: Rec = { mic, chunks: [] }
    rec.current = r
    setSeconds(0)
    return new Promise((resolve) => {
      r.done = resolve
      mic.start((pcm) => {
        if (rec.current !== r) return
        r.chunks.push(pcm)
        const s = r.chunks.length * FRAME_S
        setSeconds(Math.floor(s))   // same value = no re-render
        if (s >= WHISPER_MAX_S) finish()
      }, () => {}).catch((e) => { setError(micError(e)); finish() })
    })
  }, [finish])

  useEffect(() => () => { rec.current?.mic.stop(); rec.current = null }, [])
  return { recording: seconds != null, seconds: seconds ?? 0, error, start, stop: finish }
}

/** Take over: stream the mic to the caller as agent_audio (≈120 ms per message). */
export function useTalk(callId: string, fire: (m: ConsoleClientMsg) => boolean) {
  const [on, setOn] = useState(false)
  const [level, setLevel] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const mic = useRef<MicCapture | null>(null)

  const stop = useCallback(() => {
    mic.current?.stop(); mic.current = null
    setOn(false); setLevel(0)
  }, [])

  const start = useCallback(() => {
    if (mic.current) return
    setError(null)
    const m = new MicCapture()
    mic.current = m
    setOn(true)
    let batch: ArrayBuffer[] = []
    m.start((pcm) => {
      batch.push(pcm)
      if (batch.length < 3) return
      const ok = fire({ type: 'agent_audio', call_id: callId, audio: toBase64(concatPcm(batch)), rate: MIC_RATE })
      batch = []
      if (!ok) { setError('Console disconnected; your voice is not reaching the caller.'); stop() }
    }, (rms) => setLevel(rms)).catch((e) => { setError(micError(e)); stop() })
  }, [callId, fire, stop])

  useEffect(() => () => { mic.current?.stop(); mic.current = null }, [callId])
  return { on, level, error, start, stop, toggle: () => (mic.current ? stop() : start()) }
}
