import { afterEach, expect, it, vi } from 'vitest'
import { createApp, h, nextTick, ref, type App } from 'vue'
import RunLogs from './components/RunLogs.vue'
import { runFixture } from './workflow/fixtures'
import { setLocale } from './i18n'
let app: App | undefined, host: HTMLElement | undefined
const response = (data: unknown) => ({ ok: true, json: async () => data }) as Response
const page = (extra = {}) => ({ available: true, events: [{ seq: 1, timestamp: '2026-11-15T00:00:00Z', level: 'info', event: 'request.started', call_id: 'c1' }, { seq: 2, timestamp: '2026-11-15T00:00:01Z', level: 'warning', event: 'extension.new' }], next_after_seq: 2, next_before_seq: 1, has_more: false, last_seq: 2, complete: true, integrity: 'ok', truncated: false, write_error: false, policy: { level: 'info', content_enabled: true }, ...extra })
async function settle() { for (let i = 0; i < 20; i++) await Promise.resolve(); await nextTick() }
function mount(run = ref(runFixture({ id: 'r1', project_id: 'p1', audio_id: 'a1', nodes: [] }))) { host = document.createElement('div'); document.body.append(host); app = createApp({ render: () => h(RunLogs, { run: run.value }) }); app.mount(host) }
afterEach(() => { app?.unmount(); host?.remove(); vi.unstubAllGlobals(); setLocale('zh-CN') })
it('renders actual events, preserves unknown codes and loads escaped detail only on expansion across locales', async () => {
  const fetcher = vi.fn().mockResolvedValueOnce(response(page())).mockResolvedValueOnce(response({ seq: 1, body: '<img src=x onerror=alert(1)>', data: { usage: { total_tokens: 20 } } })); vi.stubGlobal('fetch', fetcher); mount(); await settle()
  expect(fetcher).toHaveBeenCalledTimes(1); expect(host!.textContent).toContain('请求开始'); expect(host!.textContent).toContain('extension.new'); expect(host!.querySelector('[data-log-legacy]')).toBeNull()
  host!.querySelector('details')!.open = true; host!.querySelector('details')!.dispatchEvent(new Event('toggle')); await settle(); expect(fetcher.mock.calls[1][0]).toMatch(/logs\/1$/); expect(host!.textContent).toContain('<img src=x onerror=alert(1)>'); expect(host!.querySelector('img')).toBeNull(); expect(host!.textContent).toContain('total_tokens')
  setLocale('en'); await settle(); expect(host!.textContent).toContain('Request started'); expect(host!.textContent).toContain('Include content'); expect(fetcher).toHaveBeenCalledTimes(2)
})
it('shows legacy only when the backend explicitly declares it', async () => {
  const fetcher = vi.fn().mockRejectedValueOnce(new Error('network down')).mockResolvedValueOnce(response(page({ available: false, events: [], policy: null, integrity: 'legacy' }))); vi.stubGlobal('fetch', fetcher); mount(); await settle(); expect(host!.querySelector('[data-log-legacy]')).toBeNull(); expect(host!.textContent).toContain('network down')
  host!.querySelector<HTMLButtonElement>('[data-log-refresh]')!.click(); await settle(); expect(host!.querySelector('[data-log-legacy]')!.textContent).toContain('状态时间线'); expect(host!.querySelector('[data-log-download]')).toBeNull(); expect(host!.querySelector('[data-log-integrity]')).toBeNull()
})

it('applies text filters with Enter and resets the content selection for a different run', async () => {
  const fetcher = vi.fn().mockResolvedValue(response(page())); vi.stubGlobal('fetch', fetcher)
  const run = ref(runFixture({ id: 'r1', project_id: 'p1', audio_id: 'a1', nodes: [] })); mount(run); await settle()
  for (const key of ['stage', 'call_id', 'event']) {
    const input = host!.querySelector<HTMLInputElement>(`[data-log-filter="${key}"]`)!; input.value = `${key}-value`; input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); await settle(); expect(fetcher.mock.calls[fetcher.mock.calls.length - 1][0]).toContain(`${key}=${key}-value`)
  }
  const content = host!.querySelector<HTMLInputElement>('.run-log-content input')!; content.checked = true; content.dispatchEvent(new Event('change', { bubbles: true })); await settle(); expect(content.checked).toBe(true)
  run.value = runFixture({ id: 'r2', project_id: 'p2', audio_id: 'a2', nodes: [] }); await settle(); expect(host!.querySelector<HTMLInputElement>('.run-log-content input')!.checked).toBe(false)
})
it('uses friendly labels for the actual adapter events in both languages', async () => {
  const codes = ['request.headers', 'request.response', 'request.retry', 'review.completed', 'repair.completed', 'tool.result', 'asr.task_status', 'asr.stream_sent', 'asr.stream_summary', 'asr.cancel_result']; vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(page({ events: codes.map((event, i) => ({ seq: i + 1, timestamp: '2026-11-15T00:00:00Z', level: 'info', event })) })))); mount(); await settle()
  for (const language of ['zh-CN', 'en']) { setLocale(language); await settle(); for (const code of codes) expect([...host!.querySelectorAll('summary strong')].map(e => e.textContent)).not.toContain(code) }
})

it('localizes recovered tail integrity in both languages', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(page({ integrity: 'recovered_tail' })))); mount(); await settle(); expect(host!.querySelector('[data-log-integrity]')!.textContent).toContain('已恢复断尾记录'); setLocale('en'); await settle(); expect(host!.querySelector('[data-log-integrity]')!.textContent).toContain('Recovered an incomplete log tail')
})
