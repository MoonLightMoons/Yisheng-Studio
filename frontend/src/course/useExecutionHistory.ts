import { ref } from 'vue'
import { courseRequest } from './api'
import { pageQuery, type CourseFilters } from './useCoursePage'
import { emptyPage, type Execution, type Page } from './types'
export function useExecutionHistory(base: string, reportError: (reason: unknown) => void) {
  const page = ref(emptyPage<Execution>())
  const loading = ref(false)
  const updates = new Map<string, Execution>()
  let filters: CourseFilters = {}, requestedOffset = 0
  let sequence = 0, alive = true
  function sync(value: Execution) {
    if (!alive) return
    updates.set(value.id, value)
    if (filters.status) return
    page.value = { ...page.value, items: page.value.items.map(item => item.id === value.id ? { ...item, ...value } : item) }
  }
  async function load(offset = requestedOffset) {
    requestedOffset = offset
    const ticket = ++sequence
    // A detail/cancel result received after this request takes precedence over its stale list projection.
    const before = new Map(updates)
    const filterByStatus = Boolean(filters.status)
    loading.value = true
    try {
      const value = await courseRequest<Page<Execution>>(`${base}?${pageQuery(offset, filters)}`)
      if (!alive || ticket !== sequence) return
      page.value = { ...value, items: value.items.map(item => {
        const update = updates.get(item.id)
        return !filterByStatus && update && before.get(item.id) !== update ? { ...item, ...update } : item
      }) }
    } catch (reason) { if (alive && ticket === sequence) reportError(reason) }
    finally { if (alive && ticket === sequence) loading.value = false }
  }
  function search(next: CourseFilters) {
    filters = { ...next }
    page.value = emptyPage()
    return load(0)
  }
  function dispose() { alive = false; sequence++; updates.clear() }
  return { page, loading, sync, load, search, dispose }
}
