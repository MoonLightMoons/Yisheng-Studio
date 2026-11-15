import { ref, watch, onBeforeUnmount, type Ref } from 'vue'
import { API_BASE_URL, parseApiError } from '../api'
import { message } from '../i18n'
import type { WorkflowRun } from '../stores/workflow'
export interface LogEvent { seq: number; timestamp: string; level: string; event: string; node_id?: string | null; stage?: string | null; call_id?: string | null; [key: string]: unknown }
export interface LogPage { available: boolean; events: LogEvent[]; next_after_seq: number | null; next_before_seq: number | null; has_more: boolean; last_seq: number; complete: boolean; integrity: string; truncated: boolean; write_error: boolean; policy: { level: string; content_enabled: boolean } | null }
export function readLogPage(value: unknown): LogPage {
  const p = value as LogPage
  const safeInteger = (v: unknown) => Number.isSafeInteger(v) && Number(v) >= 0
  const cursor = (v: unknown) => v === null || safeInteger(v)
  const level = (v: unknown) => typeof v === 'string' && ['debug', 'info', 'warning', 'error'].includes(v)
  if (!p || typeof p.available !== 'boolean' || !Array.isArray(p.events) || !p.events.every(e => e && safeInteger(e.seq) && e.seq > 0 && typeof e.timestamp === 'string' && level(e.level) && typeof e.event === 'string') || !cursor(p.next_after_seq) || !cursor(p.next_before_seq) || !safeInteger(p.last_seq) || typeof p.complete !== 'boolean' || typeof p.has_more !== 'boolean' || typeof p.integrity !== 'string' || typeof p.truncated !== 'boolean' || typeof p.write_error !== 'boolean' || (p.policy !== null && (!p.policy || !level(p.policy.level) || typeof p.policy.content_enabled !== 'boolean'))) throw message('workflow.logsInvalid')
  return p
}
export function useRunLogs(run: Ref<WorkflowRun | null | undefined>) {
  const events = ref<LogEvent[]>([]), page = ref<LogPage | null>(null), error = ref<unknown>(null)
  const filters = ref({ level: '', node_id: '', stage: '', event: '', call_id: '' })
  const paused = ref(false), loading = ref(false), downloading = ref(false), more = ref(false)
  const details = ref<Record<number, unknown>>({}), detailErrors = ref<Record<number, unknown>>({})
  let generation = 0, timer: ReturnType<typeof setTimeout> | null = null, after: number | null = null, before: number | null = null
  const controllers = new Set<AbortController>()
  function stopTimer() { if (timer) clearTimeout(timer); timer = null }
  function invalidate() { generation++; stopTimer(); controllers.forEach(c => c.abort()); controllers.clear(); loading.value = false; downloading.value = false }
  function endpoint() { const r = run.value; return r ? `${API_BASE_URL}/projects/${encodeURIComponent(r.project_id)}/audios/${encodeURIComponent(r.audio_id)}/workflow-runs/${encodeURIComponent(r.id)}/logs` : '' }
  function query() { const q = new URLSearchParams(); for (const [k, v] of Object.entries(filters.value)) if (v.trim()) q.set(k, v.trim()); return q }
  async function request(direction: 'latest' | 'before' | 'after' = 'latest') {
    const url = endpoint(); if (!url || loading.value) return
    const token = generation, controller = new AbortController(); controllers.add(controller)
    const q = query(); q.set('limit', '100')
    if (direction === 'before' && before !== null) q.set('before_seq', String(before))
    if (direction === 'after' && after !== null) q.set('after_seq', String(after))
    loading.value = true; error.value = null
    try {
      const response = await fetch(`${url}?${q}`, { signal: controller.signal }); if (!response.ok) throw await parseApiError(response)
      const result = readLogPage(await response.json()); if (token !== generation) return
      page.value = result
      events.value = [...new Map([...events.value, ...result.events].map(e => [e.seq, e])).values()].sort((a, b) => a.seq - b.seq)
      if (direction !== 'before') after = result.next_after_seq ?? after
      if (direction !== 'after') { before = result.next_before_seq; more.value = result.has_more }
    } catch (reason) { if (token === generation && !controller.signal.aborted) error.value = reason }
    finally { controllers.delete(controller); if (token === generation) { loading.value = false; schedule() } }
  }
  function schedule() { stopTimer(); if (!paused.value && page.value?.available && (!page.value.complete || (after !== null && after < page.value.last_seq)) && !error.value) timer = setTimeout(() => void request('after'), 1800) }
  function refresh() { invalidate(); events.value = []; page.value = null; error.value = null; details.value = {}; detailErrors.value = {}; after = before = null; more.value = false; void request() }
  function togglePause() { paused.value = !paused.value; stopTimer(); if (!paused.value) void request('after') }
  async function detail(seq: number) {
    if (details.value[seq]) return
    const token = generation, controller = new AbortController(); controllers.add(controller)
    try { const response = await fetch(`${endpoint()}/${seq}`, { signal: controller.signal }); if (!response.ok) throw await parseApiError(response); const value = await response.json(); if (token === generation) { details.value[seq] = value; delete detailErrors.value[seq] } }
    catch (reason) { if (token === generation && !controller.signal.aborted) detailErrors.value[seq] = reason }
    finally { controllers.delete(controller) }
  }
  async function download(includeContent: boolean) {
    if (downloading.value) return
    const token = generation, controller = new AbortController(); controllers.add(controller); downloading.value = true
    const q = query(); if (includeContent) q.set('include_content', 'true')
    try { const response = await fetch(`${endpoint()}/download?${q}`, { signal: controller.signal }); if (!response.ok) throw await parseApiError(response); const blob = await response.blob(); if (token !== generation) return
      const url = URL.createObjectURL(blob); const a = document.createElement('a'); a.href = url; a.download = `${run.value!.id}-logs.jsonl`; a.click(); URL.revokeObjectURL(url)
    } catch (reason) { if (token === generation && !controller.signal.aborted) error.value = reason }
    finally { controllers.delete(controller); if (token === generation) downloading.value = false }
  }
  watch(() => [run.value?.project_id, run.value?.audio_id, run.value?.id], refresh, { immediate: true })
  watch(filters, refresh, { deep: true })
  onBeforeUnmount(invalidate)
  return { events, page, error, filters, paused, loading, downloading, more, details, detailErrors, refresh, togglePause, earlier: () => request('before'), detail, download }
}
