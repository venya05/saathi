import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Dev: proxy REST + WebSockets to the FastAPI backend (default :8080; BACKEND_PORT overrides).
const backend = `localhost:${process.env.BACKEND_PORT ?? 8080}`

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': `http://${backend}`,
      '/healthz': `http://${backend}`,
      '/ws': { target: `ws://${backend}`, ws: true },
    },
  },
})
