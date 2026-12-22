import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Preserve the browser's Host header so DRF builds same-origin media and page
// URLs. Session cookies and CSRF checks can use the same origin in development.
const django = { target: 'http://127.0.0.1:8000', changeOrigin: false }

export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: { '/api/': django, '/media/': django },
  },
})
