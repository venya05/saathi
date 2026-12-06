// "Call Saathi yourself" (6 Dec, docs/API.md §1 `sandbox`): a real voice call from /call in sandbox mode (dry-run,
// nothing real changes), optionally on a given SOP version, scored afterwards as a Test Call Lab run (persona "You").
// The call opens in a new tab; when it starts, that tab announces its run_id through localStorage, so the page
// that opened it (Test Call Lab or SOPs) can show the scorecard in its list.
import { useEffect, useRef } from 'react'

export type SandboxCaller = { id: string; name: string; phone: string; lang: string }
/** The two demo callers. Ids are the seed ids (`/api/customers/demo` doesn't send ids yet). */
export const SANDBOX_CALLERS: SandboxCaller[] = [
  { id: 'c01', name: 'Ramesh', phone: '+919800000210', lang: 'Hinglish' },
  { id: 'c02', name: 'Priya', phone: '+919400000031', lang: 'Tamil-English' },
]

export type SandboxTarget = { area?: string | null; version?: number | null }
export type SandboxRun = { run_id: string; area?: string | null; version?: number | null; customer: string; at: number }
const KEY = 'saathi.sandbox_run'

export function sandboxUrl(c: SandboxCaller, t: SandboxTarget = {}): string {
  const q = new URLSearchParams({ sandbox: '1', customer_id: c.id, phone: c.phone, name: c.name })
  if (t.area) q.set('sop_area', t.area)
  if (t.area && t.version) q.set('sop_version', String(t.version))
  return `/call?${q}`
}

export function openSandboxCall(c: SandboxCaller, t: SandboxTarget = {}) {
  window.open(sandboxUrl(c, t), '_blank')
}

/** Called by the /call page when a sandbox call starts (the run exists from the start). */
export function announceSandboxRun(r: SandboxRun) {
  try { localStorage.setItem(KEY, JSON.stringify(r)) } catch { /* private mode */ }
}

/** Calls `f` when a sandbox call starts in another tab of this browser. */
export function useSandboxRuns(f: (r: SandboxRun) => void) {
  const ref = useRef(f)
  useEffect(() => { ref.current = f })
  useEffect(() => {
    const on = (e: StorageEvent) => {
      if (e.key !== KEY || !e.newValue) return
      try { ref.current(JSON.parse(e.newValue) as SandboxRun) } catch { /* ignore */ }
    }
    window.addEventListener('storage', on)
    return () => window.removeEventListener('storage', on)
  }, [])
}
