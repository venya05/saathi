import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Dev: proxy REST + WebSockets to the FastAPI backend on :8080 (no CORS, same-origin mic page).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://localhost:8080',
      '/healthz': 'http://localhost:8080',
      '/ws': { target: 'ws://localhost:8080', ws: true },
    },
  },
})
