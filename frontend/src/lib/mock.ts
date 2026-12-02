// THE mock switch. Live-first pages (Console, Copilot, Settings) fall back to sample data in src/mocks/ when the backend can't be reached.
// Dev server only: a production build (`npm run build`) never uses sample data, whatever VITE_USE_MOCKS says; it shows
// the "Backend offline" banner instead. In dev, turn mocks off with VITE_USE_MOCKS=0 (`VITE_USE_MOCKS=0 npm run dev`).
// With mocks off every page talks only to the backend described in docs/API.md.
import { api } from './ws'

export const USE_MOCKS: boolean = import.meta.env.DEV && import.meta.env.VITE_USE_MOCKS !== '0'

export const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms))

/** For endpoints that already exist: always try the backend; only if it can't be reached (network error or
 *  5xx from the dev proxy) and mocks are on, use `mock()`. Returns which one answered. */
export async function liveOrMock<T>(path: string, mock: () => T | Promise<T>, init?: RequestInit): Promise<{ data: T; sample: boolean }> {
  try {
    return { data: await api<T>(path, init), sample: false }
  } catch (e) {
    if (!USE_MOCKS || !/offline|fetch|network|gateway|unavailable|50\d/i.test(String((e as Error).message))) throw e
    return { data: structuredClone(await mock()), sample: true }
  }
}
