// Is the backend reachable? One shared status for the whole tab, shown as the "Backend offline" banner.
// Checks GET /api/health at start, again whenever a REST call fails to reach the server, and every 10 s while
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

/** GET /api/health (on Cloud Run /healthz is taken by Google's front end and answers with its own 404 page).
 *  A backend from before /api/health existed answers 404 there, so fall back to /healthz for it. */
async function healthy(): Promise<boolean> {
  const get = (path: string) => fetch(apiUrl(path), { signal: AbortSignal.timeout(15000), cache: 'no-store' })
  let r = await get('/api/health')
  if (r.status === 404) r = await get('/healthz')
  return r.ok && (await r.json().catch(() => null))?.ok === true
}

/** Cloud Run with min instances 0 can take a few seconds to wake up, so allow 15 s. */
export function checkBackend(): Promise<void> {
  inflight ??= healthy()
    .then((ok) => set(ok ? 'online' : 'offline'))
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
