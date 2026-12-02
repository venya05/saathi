// Demo access code (docs/API.md "Demo access code + daily voice cap"). The deployed backend asks for it on actions
// that spend Gemini money; the local backend has none, so in dev nobody is ever asked.
// The code is asked for once (only when the server says it's missing or wrong), kept in localStorage, and sent
// on every REST call (X-Demo-Code) and on /ws/call, /ws/sop, /ws/console, /ws/listen/{id} (?code=).
import { useSyncExternalStore } from 'react'

const KEY = 'saathi.demo_code'

export function getCode(): string {
  try { return localStorage.getItem(KEY) ?? '' } catch { return '' }
}
export function clearCode() {
  try { localStorage.removeItem(KEY) } catch { /* private mode */ }
}

/** Sockets that need the code. */
export const CODE_SOCKETS = ['/ws/call', '/ws/sop', '/ws/console', '/ws/listen']  // /ws/listen/{call_id} matches too

// ---- the one-time prompt: one open at a time, shared by every caller that needs it ----
type Ask = { message: string; resolve: (code: string | null) => void }
let ask: Ask | null = null
let waiting: Promise<string | null> | null = null
const subs = new Set<() => void>()
const emit = () => subs.forEach((f) => f())

/** Clear the stored code and ask for a new one. Resolves with the code, or null if the person cancels. */
export function requestCode(message?: string): Promise<string | null> {
  clearCode()
  waiting ??= new Promise<string | null>((resolve) => {
    ask = { message: message || 'This demo needs an access code. Enter the code you were given.', resolve }
    emit()
  })
  return waiting
}

/** Called by the prompt. */
export function answerCode(code: string | null) {
  const a = ask
  const c = code?.trim() || null
  if (c) try { localStorage.setItem(KEY, c) } catch { /* private mode: works for this page only */ }
  ask = null; waiting = null; emit()
  a?.resolve(c)
}

export function useCodePrompt(): Ask | null {
  return useSyncExternalStore((f) => { subs.add(f); return () => subs.delete(f) }, () => ask)
}
