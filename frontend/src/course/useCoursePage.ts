import { onUnmounted, ref } from 'vue'
import { displayError } from '../i18n'
import { courseRequest } from './api'
import { emptyPage, type Page } from './types'

export type CourseFilters = Record<string, string>

export function pageQuery(offset: number, filters: CourseFilters) {
  const query = new URLSearchParams({ limit: '20', offset: String(offset) })
  for (const [key, value] of Object.entries(filters)) {
    if (value.trim()) query.set(key, value.trim())
  }
  return query.toString()
}

export function useCoursePage<T>(path: string) {
  const page = ref<Page<T>>(emptyPage<T>())
  const loading = ref(false)
  const error = ref('')
  let filters: CourseFilters = {}
  let requestedOffset = 0
  let sequence = 0
  onUnmounted(() => { sequence++ })

  async function load(offset = requestedOffset) {
    const ticket = ++sequence
    requestedOffset = offset
    loading.value = true
    error.value = ''
    try {
      const result = await courseRequest<Page<T>>(`${path}?${pageQuery(offset, filters)}`)
      if (ticket !== sequence) return
      const lastOffset = Math.max(0, Math.ceil(result.total / result.limit) - 1) * result.limit
      if (!result.items.length && lastOffset < offset) {
        await load(lastOffset)
      } else {
        page.value = result
      }
    } catch (reason) {
      if (ticket === sequence) error.value = displayError(reason)
    } finally {
      if (ticket === sequence) loading.value = false
    }
  }

  function search(next: CourseFilters) {
    filters = { ...next }
    return load(0)
  }

  return { page, loading, error, load, search }
}
