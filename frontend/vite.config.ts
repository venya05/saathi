import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Dev: proxy REST + WebSockets to the FastAPI backend (default :8080; BACKEND_PORT overrides).
const backend = `127.0.0.1:${process.env.BACKEND_PORT ?? 8080}` // not "localhost": Node may resolve it to ::1 while uvicorn binds 127.0.0.1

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
