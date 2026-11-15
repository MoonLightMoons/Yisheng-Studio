// @vitest-environment node
import { afterEach, expect, it, vi } from 'vitest'

afterEach(() => { vi.unstubAllEnvs(); vi.resetModules() })
async function config(port: string | undefined) {
  vi.stubEnv('VOICETRANSL_DEV_BACKEND_PORT', port)
  vi.resetModules()
  return (await import('../vite.config')).default as { server: { port: number; proxy: Record<string, unknown> } }
}
it('preserves the ordinary dev port and websocket API proxy defaults', async () => {
  for (const port of [undefined, '']) {
    const value = await config(port)
    expect(value.server.port).toBe(5173)
    expect(value.server.proxy['/api']).toEqual({ target: 'http://127.0.0.1:8000', ws: true })
  }
})
it('uses the server-only backend port without changing the frontend port', async () => {
  for (const port of ['8001', '5189', '1', '65535', '08001']) {
    const value = await config(port)
    expect(value.server.port).toBe(5173)
    expect(value.server.proxy['/api']).toEqual({ target: `http://127.0.0.1:${Number(port)}`, ws: true })
  }
})
it('rejects invalid backend ports while loading Vite configuration', async () => {
  for (const port of ['0', '65536', '-1', '1.5', '1e3', '0x1f40', ' 8001', '8001 ', ' ', 'abc', '8001/api', 'Infinity']) {
    await expect(config(port)).rejects.toThrow('VOICETRANSL_DEV_BACKEND_PORT must be a decimal integer from 1 to 65535')
  }
})
