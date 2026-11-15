import { ref } from 'vue'
import { message, t } from '../i18n'

// Course credentials never use the standalone user-editable backend address.
export const COURSE_API_BASE = (import.meta.env.VITE_COURSE_API_BASE_URL || '/api/v1').replace(/\/+$/, '')
export interface CourseUser { id: number; username: string; displayName: string; role: string; status: string }
export const courseUser = ref<CourseUser | null>(null)
let bearer = ''
let generation = 0
const controllers = new Set<AbortController>()
const resetHandlers = new Set<() => void>()
export function onCourseReset(handler: () => void) { resetHandlers.add(handler); return () => { resetHandlers.delete(handler) } }
export function clearCourseSession() {
  generation++; bearer = ''; courseUser.value = null
  for (const controller of controllers) controller.abort()
  controllers.clear()
  for (const handler of resetHandlers) handler()
}
export function coursePath(path: string) {
  if (!path.startsWith('/') || path.startsWith('//') || /[?#\\]/.test(path.split('?')[0]!)) throw message('course.invalidResponse')
  return `${COURSE_API_BASE}${path}`
}
export async function courseFetch(path: string, init: RequestInit = {}, authenticated = true): Promise<Response> {
  const controller = new AbortController(), ticket = generation
  controllers.add(controller)
  const headers = new Headers(init.headers)
  if (authenticated) {
    if (!bearer) { controllers.delete(controller); throw message('course.sessionExpired') }
    headers.set('Authorization', `Bearer ${bearer}`)
  }
  try {
    const response = await fetch(coursePath(path), { ...init, headers, credentials: 'omit', redirect: 'error', signal: controller.signal })
    if (ticket !== generation) throw new DOMException('Session changed', 'AbortError')
    if (response.status === 401 && authenticated) { clearCourseSession(); throw message('course.sessionExpired') }
    if (!response.ok) {
      const payload = await response.json().catch(() => null) as { code?: string; message?: string } | null
      const error = new Error(payload?.message || t('common.errors.requestFailed', { status: response.status }))
      Object.assign(error, { code: payload?.code, status: response.status })
      throw error
    }
    return response
  } finally { controllers.delete(controller) }
}
export async function courseRequest<T>(path: string, init: RequestInit = {}, authenticated = true): Promise<T> {
  const ticket = generation
  const response = await courseFetch(path, init, authenticated)
  const body = await response.json() as { code?: string; data?: T }
  if (ticket !== generation) throw new DOMException('Session changed', 'AbortError')
  if (body.code !== 'OK' || !Object.prototype.hasOwnProperty.call(body, 'data')) throw message('course.invalidResponse')
  return body.data as T
}
export function jsonBody(value: unknown, method = 'POST'): RequestInit { return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(value) } }
export async function login(username: string, password: string) {
  clearCourseSession()
  const result = await courseRequest<{ accessToken: string; user: CourseUser }>('/auth/login', jsonBody({ username, password }), false)
  if (!result?.accessToken || !result.user || !['ADMIN', 'USER'].includes(result.user.role)) throw message('course.invalidResponse')
  bearer = result.accessToken
  try { courseUser.value = await courseRequest<CourseUser>('/users/me') } catch (reason) { clearCourseSession(); throw reason }
}
export async function register(username: string, password: string, displayName: string) {
  return courseRequest<CourseUser>('/auth/register', jsonBody({ username, password, displayName }), false)
}
export async function courseDownload(path: string, filename: string) {
  const ticket = generation
  const response = await courseFetch(path)
  const blob = await response.blob()
  if (ticket !== generation) throw new DOMException('Session changed', 'AbortError')
  const url = URL.createObjectURL(blob)
  try { const anchor = document.createElement('a'); anchor.href = url; anchor.download = filename; anchor.click() }
  finally { setTimeout(() => URL.revokeObjectURL(url), 1000) }
}
