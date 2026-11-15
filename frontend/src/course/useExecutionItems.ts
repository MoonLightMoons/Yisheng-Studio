import { ref } from 'vue'
import { courseRequest } from './api'
import type { Page } from './types'
export interface ExecutionItem { audio_id: string; audio_name: string; run_id: string|null; status: string; index: number }
export function useExecutionItems(base: string, reportError: (reason: unknown) => void) {
  const page = ref<Page<ExecutionItem>>({ items: [], total: 0, limit: 100, offset: 0 })
  const loading = ref(false)
  let executionId = '', sequence = 0, selectedOffset = 0, alive = true
  function select(id: string) {
    executionId = id; sequence++; selectedOffset = 0
    page.value = { items: [], total: 0, limit: 100, offset: 0 }
    loading.value = false
  }
  async function load(offset = selectedOffset) {
    if (!alive || !executionId) return
    selectedOffset = offset
    const id = executionId, ticket = ++sequence
    loading.value = true
    try {
      const value = await courseRequest<Page<ExecutionItem>>(`${base}/${encodeURIComponent(id)}/items?limit=100&offset=${offset}`)
      if (alive && id === executionId && ticket === sequence) page.value = value
    } catch (reason) {
      if (alive && id === executionId && ticket === sequence) reportError(reason)
    } finally {
      if (alive && id === executionId && ticket === sequence) loading.value = false
    }
  }
  function dispose() { alive = false; sequence++ }
  return { page, loading, select, load, dispose }
}
