import { ref } from 'vue'
import { courseRequest } from './api'
import { readLogPage, type LogPage } from '../composables/runLogs'
export function useCourseLogs(reportError: (reason: unknown) => void) {
  const page = ref<LogPage|null>(null), loading = ref(false)
  let path = '', sequence = 0, alive = true
  function select(runPath: string) { path = runPath; sequence++; page.value = null; loading.value = false }
  async function load(first = false) {
    if (!alive || !path || loading.value) return
    const target = path, ticket = ++sequence
    const after = first ? 0 : page.value?.next_after_seq ?? 0
    loading.value = true
    try {
      const value = readLogPage(await courseRequest(`${target}/logs?limit=100&after_seq=${after}`))
      if (alive && path === target && ticket === sequence) page.value = value
    } catch (reason) { if (alive && path === target && ticket === sequence) reportError(reason) }
    finally { if (alive && path === target && ticket === sequence) loading.value = false }
  }
  function dispose() { alive = false; sequence++ }
  return { page, loading, select, load, dispose }
}
