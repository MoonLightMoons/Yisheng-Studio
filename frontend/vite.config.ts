import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// This server-only config only needs Node's environment, not browser globals.
declare const process: { env: Record<string, string | undefined> }
const backendPort = process.env.VOICETRANSL_DEV_BACKEND_PORT || '8000'
if (!/^[0-9]+$/.test(backendPort) || Number(backendPort) < 1 || Number(backendPort) > 65535) {
  throw new Error('VOICETRANSL_DEV_BACKEND_PORT must be a decimal integer from 1 to 65535')
}

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      '/api': { target: `http://127.0.0.1:${Number(backendPort)}`, ws: true },
    },
  },
})
