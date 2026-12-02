// THE mock switch. While Session 1 is still building endpoints, pages fall back to sample data in src/mocks/.
// Turn mocks off with VITE_USE_MOCKS=0 (e.g. `VITE_USE_MOCKS=0 npm run dev`, or in .env.local).
// With mocks off every page talks only to the backend described in docs/API.md.
import { api } from './ws'

export const USE_MOCKS: boolean = import.meta.env.VITE_USE_MOCKS !== '0'

export const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms))

/** REST call that returns `mock()` instead while mocks are on. */
export async function mockable<T>(path: string, mock: () => T | Promise<T>, init?: RequestInit): Promise<T> {
  if (USE_MOCKS) {
    await sleep(250)
    return structuredClone(await mock())
  }
  return api<T>(path, init)
}
