// Supervisor Listen: GET /ws/listen/{call_id} (docs/API.md §3). The server sends binary PCM16 mono 24 kHz frames
// (caller + Saathi, in arrival order); we only play them. Talking back (after take_over) is not wired here.
import { useCallback, useEffect, useRef, useState } from 'react'
import { Player } from './audio'
import { wsUrl } from './ws'

export type ListenStatus = 'off' | 'connecting' | 'on' | 'ended' | 'error'

export function useListen(callId: string | undefined) {
  const [status, setStatus] = useState<ListenStatus>('off')
  const ref = useRef<{ ws: WebSocket; player: Player } | null>(null)

  const stop = useCallback((next: ListenStatus = 'off') => {
    const cur = ref.current
    ref.current = null
    if (cur) {
      cur.ws.onclose = null
      cur.ws.close()
      cur.player.stop()
    }
    setStatus(next)
  }, [])

  // Call it from the click handler: the AudioContext must be created on a user gesture.
  const start = useCallback(() => {
    if (!callId || ref.current) return
    const player = new Player()
    const ws = new WebSocket(wsUrl(`/ws/listen/${encodeURIComponent(callId)}`))
    ws.binaryType = 'arraybuffer'
    ref.current = { ws, player }
    setStatus('connecting')
    ws.onopen = () => {
      player.start().then(() => { if (ref.current?.ws === ws) setStatus('on') }, () => stop('error'))
    }
    ws.onmessage = (e) => { if (e.data instanceof ArrayBuffer) player.push(e.data) }
    ws.onclose = (e) => { if (ref.current?.ws === ws) stop(e.code === 4404 || e.code === 1000 ? 'ended' : 'error') }
  }, [callId, stop])

  const toggle = useCallback(() => (ref.current ? stop() : start()), [start, stop])

  // A different call (or leaving the page) closes the socket.
  useEffect(() => () => { const cur = ref.current; ref.current = null; if (cur) { cur.ws.onclose = null; cur.ws.close(); cur.player.stop() } }, [callId])

  return { status, toggle, stop }
}

export const LISTEN_LABEL: Record<ListenStatus, string> = {
  off: 'Listen', connecting: 'Connecting…', on: 'Stop listening', ended: 'Listen', error: 'Listen',
}
export const LISTEN_NOTE: Partial<Record<ListenStatus, string>> = {
  on: 'Listening live. Only you hear this.',
  ended: 'That call has ended, so there is nothing to listen to.',
  error: 'Could not connect to the call audio.',
}
