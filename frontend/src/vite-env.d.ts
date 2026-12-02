/// <reference types="vite/client" />
interface ImportMetaEnv {
  /** Backend origin for REST and WebSockets, e.g. https://saathi-backend-xxxx.a.run.app. Empty = same origin (dev proxy). */
  readonly VITE_API_BASE?: string
  /** Dev server only: "0" turns sample-data fallbacks off. Ignored by production builds. */
  readonly VITE_USE_MOCKS?: string
}
