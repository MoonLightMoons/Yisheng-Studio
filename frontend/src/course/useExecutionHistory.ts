import { ref } from 'vue'
import { courseRequest } from './api'
import { emptyPage, type Execution, type Page } from './types'
export function useExecutionHistory(base: string, reportError: (reason: unknown) => void) {
  const page = ref(emptyPage<Execution>())
  const loading = ref(false)
  const updates = new Map<string, Execution>()
  let sequence = 0, alive = true
  function sync(value: Execution) {
    if (!alive) return
    updates.set(value.id, value)
    page.value = { ...page.value, items: page.value.items.map(item => item.id === value.id ? { ...item, ...value } : item) }
  }
  async function load(offset = page.value.offset) {
    const ticket = ++sequence
    // A detail/cancel result received after this request takes precedence over its stale list projection.
    const before = new Map(updates)
    loading.value = true
    try {
      const value = await courseRequest<Page<Execution>>(`${base}?limit=20&offset=${offset}`)
      if (!alive || ticket !== sequence) return
      page.value = { ...value, items: value.items.map(item => {
        const update = updates.get(item.id)
        return update && before.get(item.id) !== update ? { ...item, ...update } : item
      }) }
    } catch (reason) { if (alive && ticket === sequence) reportError(reason) }
    finally { if (alive && ticket === sequence) loading.value = false }
  }
  function dispose() { alive = false; sequence++; updates.clear() }
  return { page, loading, sync, load, dispose }
}
