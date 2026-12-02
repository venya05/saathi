// Who this console window is: a name and a console role (agent or supervisor). Sent in `hello` on /ws/console:
// the name is `by` on later messages and the address for whispers to the agent (docs/API.md §2).
//
// Saved per browser (localStorage) so a new window starts as the last person chosen, AND pinned per window
// (sessionStorage), so two windows of the same browser can be two people: Asha (agent) and Venya (supervisor).
import { useSyncExternalStore } from 'react'

export type ConsoleRole = 'agent' | 'supervisor'
export type Identity = { name: string; role: ConsoleRole }

const NAME = 'saathi.name'
const ROLE = 'saathi.console_role'
export const DEFAULT_NAME = 'Asha'
export const ROLE_LABEL: Record<ConsoleRole, string> = { agent: 'Agent', supervisor: 'Supervisor' }

function read(store: Storage | undefined, key: string): string | null {
  try { return store?.getItem(key) ?? null } catch { return null }
}
function write(store: Storage | undefined, key: string, v: string) {
  try { store?.setItem(key, v) } catch { /* private mode: this page only */ }
}
const session = typeof sessionStorage === 'undefined' ? undefined : sessionStorage
const local = typeof localStorage === 'undefined' ? undefined : localStorage

function load(): Identity {
  const name = (read(session, NAME) ?? read(local, NAME) ?? '').trim() || DEFAULT_NAME
  const role: ConsoleRole = (read(session, ROLE) ?? read(local, ROLE)) === 'supervisor' ? 'supervisor' : 'agent'
  // Pin it to this window, so another window changing the browser default doesn't change who this one is.
  write(session, NAME, name); write(session, ROLE, role)
  return { name, role }
}

let current = load()
const subs = new Set<() => void>()

export const getIdentity = (): Identity => current
export const getName = (): string => current.name

export function setIdentity(next: Identity) {
  const name = next.name.trim().slice(0, 40) || DEFAULT_NAME
  current = { name, role: next.role }
  for (const s of [session, local]) { write(s, NAME, name); write(s, ROLE, next.role) }
  subs.forEach((f) => f())
}

export function subscribeIdentity(f: () => void): () => void {
  subs.add(f)
  return () => { subs.delete(f) }
}

export function useIdentity(): Identity {
  return useSyncExternalStore(subscribeIdentity, getIdentity)
}
