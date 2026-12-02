// Is the backend reachable? One shared status for the whole tab, shown as the "Backend offline" banner.
// Checks GET /healthz at start, again whenever a REST call fails to reach the server, and every 10 s while
// offline (so the banner clears by itself when the backend comes back, e.g. after a Cloud Run cold start).
import { useSyncExternalStore } from 'react'
import { apiUrl } from './ws'

export type BackendStatus = 'checking' | 'online' | 'offline'

let status: BackendStatus = 'checking'
const subs = new Set<() => void>()
let inflight: Promise<void> | null = null
let timer: number | undefined

function set(s: BackendStatus) {
  if (s === status) return
  status = s
  subs.forEach((f) => f())
}

/** Ping /healthz. Cloud Run with min instances 0 can take a few seconds to wake up, so allow 15 s. */
export function checkBackend(): Promise<void> {
  inflight ??= fetch(apiUrl('/healthz'), { signal: AbortSignal.timeout(15000), cache: 'no-store' })
    .then((r) => set(r.ok ? 'online' : 'offline'))
    .catch(() => set('offline'))
    .finally(() => {
      inflight = null
      window.clearTimeout(timer)
      if (status === 'offline') timer = window.setTimeout(() => void checkBackend(), 10000)
    })
  return inflight
}

/** Called by api() when a request could not reach the server (network error or a gateway 502–504). */
export function reportUnreachable() {
  void checkBackend()
}

/** Called by api() on any real answer from the server. */
export function reportReachable() {
  set('online')
}

export function useBackendStatus(): BackendStatus {
  return useSyncExternalStore(
    (f) => {
      subs.add(f)
      if (status === 'checking' && !inflight) void checkBackend()
      return () => subs.delete(f)
    },
    () => status,
  )
}
