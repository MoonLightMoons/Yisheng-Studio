import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, ref, nextTick, type App } from 'vue'
import { useRunLogs, readLogPage } from './runLogs'
import { runFixture } from '../workflow/fixtures'
const event = (seq: number) => ({ seq, timestamp: '2026-11-15T00:00:00Z', level: 'info', event: 'request.started' })
const page = (extra = {}) => ({ available: true, events: [event(10)], next_after_seq: 10, next_before_seq: 10, has_more: true, last_seq: 10, complete: false, integrity: 'ok', truncated: false, write_error: false, policy: { level: 'info', content_enabled: false }, ...extra })
const response = (body: unknown) => ({ ok: true, json: async () => body }) as Response
let app: App | undefined
let host: HTMLElement | undefined
function mount() {
  const run = ref(runFixture({ id: 'r1', project_id: 'p1', audio_id: 'a1' }))
  let logs!: ReturnType<typeof useRunLogs>
  host = document.createElement('div'); document.body.append(host)
  app = createApp(defineComponent({ setup() { logs = useRunLogs(run); return () => null } })); app.mount(host)
  return { logs, run }
}
async function settle() { for (let i = 0; i < 20; i++) await Promise.resolve(); await nextTick() }
afterEach(() => { app?.unmount(); host?.remove(); vi.unstubAllGlobals(); vi.useRealTimers() })
describe('run log requests', () => {
  it('rejects invalid flags, policy levels and unsafe sequence numbers', () => {
    for (const invalid of [{ truncated: 1 }, { write_error: null }, { integrity: false }, { policy: { level: 'trace', content_enabled: true } }, { policy: { level: 'info', content_enabled: 'true' } }, { last_seq: -1 }, { last_seq: Number.MAX_SAFE_INTEGER + 1 }, { next_after_seq: -1 }, { next_before_seq: Number.MAX_SAFE_INTEGER + 1 }, { events: [event(Number.MAX_SAFE_INTEGER + 1)] }]) expect(() => readLogPage(page(invalid))).toThrow()
  })
  it('pages backwards and deduplicates overlap without changing the live cursor', async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(response(page())).mockResolvedValueOnce(response(page({ events: [event(9), event(10)], next_before_seq: 9, next_after_seq: 10, has_more: false }))).mockResolvedValueOnce(response(page({ events: [event(11)], next_after_seq: 11, complete: true, last_seq: 11 })))
    vi.stubGlobal('fetch', fetcher); const { logs } = mount(); await settle()
    await logs.earlier(); expect(logs.events.value.map(e => e.seq)).toEqual([9, 10]); expect(fetcher.mock.calls[1][0]).toContain('before_seq=10')
    logs.togglePause(); logs.togglePause(); await settle(); expect(fetcher.mock.calls[2][0]).toContain('after_seq=10'); expect(logs.events.value.map(e => e.seq)).toEqual([9, 10, 11])
  })
  it('advances through filtered empty pages and drains terminal tail before stopping', async () => {
    vi.useFakeTimers(); const fetcher = vi.fn().mockResolvedValueOnce(response(page({ events: [], next_after_seq: 20, next_before_seq: 11, last_seq: 20 }))).mockResolvedValueOnce(response(page({ events: [], next_after_seq: 30, last_seq: 40, complete: true }))).mockResolvedValueOnce(response(page({ events: [event(40)], next_after_seq: 40, last_seq: 40, complete: true })))
    vi.stubGlobal('fetch', fetcher); const { logs } = mount(); await settle(); await vi.advanceTimersByTimeAsync(1800); expect(fetcher.mock.calls[1][0]).toContain('after_seq=20'); await vi.advanceTimersByTimeAsync(1800); expect(fetcher.mock.calls[2][0]).toContain('after_seq=30'); await vi.advanceTimersByTimeAsync(10000); expect(fetcher).toHaveBeenCalledTimes(3); expect(logs.events.value[0].seq).toBe(40)
  })
  it('aborts old filters and ignores late failure and finally', async () => {
    let reject!: (reason: unknown) => void
    const fetcher = vi.fn().mockImplementationOnce(() => new Promise((_, fail) => { reject = fail })).mockResolvedValueOnce(response(page({ events: [event(22)], complete: true })))
    vi.stubGlobal('fetch', fetcher); const { logs } = mount(); logs.filters.value.stage = 'review'; await settle(); expect(fetcher.mock.calls[0][1].signal.aborted).toBe(true); reject(new Error('old failure')); await settle(); expect(logs.error.value).toBeNull(); expect(logs.events.value[0].seq).toBe(22); expect(logs.loading.value).toBe(false); expect(fetcher.mock.calls[1][0]).toContain('stage=review')
  })
  it('isolates runs and cancels detail and download on close', async () => {
    const fetcher = vi.fn().mockResolvedValue(response(page({ complete: true }))); vi.stubGlobal('fetch', fetcher)
    const { logs, run } = mount(); await settle(); fetcher.mockImplementation(() => new Promise(() => {})); void logs.detail(10); void logs.download(false)
    run.value = runFixture({ id: 'r2', project_id: 'p2', audio_id: 'a2' }); await settle(); expect(fetcher.mock.calls[1][1].signal.aborted).toBe(true); expect(fetcher.mock.calls[2][1].signal.aborted).toBe(true); expect(logs.details.value).toEqual({}); expect(logs.downloading.value).toBe(false)
    app!.unmount(); app = undefined; expect(fetcher.mock.calls[3][1].signal.aborted).toBe(true)
  })
  it('distinguishes explicit legacy from malformed and failed responses', async () => {
    expect(() => readLogPage({ events: [] })).toThrow()
    const fetcher = vi.fn().mockRejectedValueOnce(new Error('network')).mockResolvedValueOnce(response(page({ available: false, events: [], complete: true })))
    vi.stubGlobal('fetch', fetcher); const { logs } = mount(); await settle(); expect(logs.page.value).toBeNull(); expect(logs.error.value).toBeInstanceOf(Error); logs.refresh(); await settle(); expect(logs.page.value?.available).toBe(false)
  })
  it('pauses only log polling and downloads the selected filtered snapshot with explicit content', async () => {
    vi.useFakeTimers(); const fetcher = vi.fn().mockResolvedValue(response(page())); vi.stubGlobal('fetch', fetcher)
    const { logs } = mount(); await settle(); logs.togglePause(); await vi.advanceTimersByTimeAsync(10000); expect(fetcher).toHaveBeenCalledTimes(1)
    logs.filters.value.call_id = 'call-22'; await settle()
    const create = vi.fn().mockReturnValue('blob:test'), revoke = vi.fn(); vi.stubGlobal('URL', class extends URL { static createObjectURL = create; static revokeObjectURL = revoke })
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    fetcher.mockResolvedValue({ ok: true, blob: async () => new Blob(['{}']) }); await logs.download(false)
    const metadataUrl = fetcher.mock.calls[fetcher.mock.calls.length - 1][0] as string; expect(metadataUrl).toContain('call_id=call-22'); expect(metadataUrl).not.toContain('include_content'); expect(click).toHaveBeenCalledTimes(1)
    await logs.download(true); expect(fetcher.mock.calls[fetcher.mock.calls.length - 1][0]).toContain('include_content=true'); expect(revoke).toHaveBeenCalledTimes(2); click.mockRestore()
  })

})
