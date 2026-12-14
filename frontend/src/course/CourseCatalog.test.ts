import { afterEach, expect, it, vi } from 'vitest'
import { createApp, nextTick, type App } from 'vue'
import { createPinia } from 'pinia'
import { setLocale } from '../i18n'
import { clearCourseSession, login } from './api'
import CourseWorkspace from './CourseWorkspace.vue'

const member = { id: 2, username: 'ordinary', displayName: 'Ordinary', role: 'USER', status: 'ACTIVE' }
const admin = { ...member, id: 1, username: 'admin', role: 'ADMIN' }
const page = (items: unknown[], total = items.length, offset = 0) => ({ items, total, offset, limit: 20 })
const ok = (data: unknown) => new Response(JSON.stringify({ code: 'OK', data }))
let app: App | undefined
let host: HTMLElement

async function mount(account: typeof member, handler: (url: URL, init?: RequestInit) => Response | Promise<Response>) {
  const mock = vi.fn((path: string, init?: RequestInit) => {
    const url = new URL(path, 'https://course.example')
    if (url.pathname.endsWith('/auth/login')) return ok({ accessToken: 'test', user: account })
    if (url.pathname.endsWith('/users/me')) return ok(account)
    return handler(url, init)
  })
  vi.stubGlobal('fetch', mock)
  setLocale('en')
  await login(account.username, 'test-password')
  host = document.createElement('div')
  document.body.append(host)
  app = createApp(CourseWorkspace, { admin: account.role === 'ADMIN' })
  app.use(createPinia()).mount(host)
  await flush()
  return mock
}

async function flush() {
  await new Promise(resolve => setTimeout(resolve, 0))
  await nextTick()
}
function button(text: string) {
  const result = [...host.querySelectorAll('button')].find(item => item.textContent?.trim() === text && !item.closest('[style*="display: none"]'))
  if (!result) throw new Error(`Button missing: ${text}`)
  return result
}
function fill(form: HTMLFormElement, query: string, value: string) {
  const input = form.querySelector<HTMLInputElement>(query)!
  input.value = value
  input.dispatchEvent(new Event(input.tagName === 'SELECT' ? 'change' : 'input', { bubbles: true }))
}

afterEach(() => {
  app?.unmount()
  app = undefined
  host?.remove()
  clearCourseSession()
  setLocale('zh-CN')
  localStorage.clear()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

it('sends all project filters with server pagination, ignores stale results and hides admin access from USER', async () => {
  let stale: (response: Response) => void = () => {}
  const request = await mount(member, url => {
    if (url.searchParams.get('name') === 'old') return new Promise(resolve => { stale = resolve })
    const offset = Number(url.searchParams.get('offset'))
    return ok(page([{ id: 'project', name: url.searchParams.get('name') || 'Default', description: '', revision: 1 }], 21, offset))
  })
  expect(host.textContent).not.toContain('User management')
  expect(host.textContent).not.toContain('Audit logs')
  const form = host.querySelector<HTMLFormElement>('form.course-filters')!
  fill(form, 'input[type="search"]', 'old')
  button('Search').click()
  fill(form, 'input[type="search"]', 'new & test')
  fill(form, 'input[type="date"]', '2026-12-01')
  button('Search').click()
  await flush()
  stale(ok(page([{ id: 'old', name: 'Stale result', revision: 1 }])))
  await flush()
  expect(host.querySelector('h2')?.textContent).toBe('new & test')
  button('Next').click()
  await flush()
  const query = new URL(request.mock.lastCall![0], 'https://course.example').searchParams
  expect(Object.fromEntries(query)).toEqual({ limit: '20', offset: '20', name: 'new & test', createdFrom: '2026-12-01' })
  button('Clear filters').click()
  await flush()
  expect(request.mock.lastCall![0]).toMatch(/projects\?limit=20&offset=0$/)
})

it('keeps the audio-group asset picker independent of the asset filters', async () => {
  const project = { id: 'project', name: 'Example project', revision: 1, description: '' }
  const wav = { id: 'a', filename: 'speech.wav', sourceLanguage: 'en', size: 220, projectId: project.id, mediaType: 'audio/wav' }
  const mp3 = { ...wav, id: 'b', filename: 'speech.mp3', mediaType: 'audio/mpeg' }
  const request = await mount(member, url => {
    if (url.pathname.endsWith('/projects')) return ok(page([project]))
    if (url.pathname.endsWith('/assets')) return ok(page(url.searchParams.has('format') ? [wav] : [wav, mp3]))
    return ok(page([]))
  })
  button('Details').click()
  await flush()
  const form = host.querySelector<HTMLFormElement>('section.course-split form.course-filters')!
  const inputs = form.querySelectorAll<HTMLInputElement>('input')
  for (const [index, value] of ['speech', 'en', 'wav'].entries()) {
    inputs[index]!.value = value
    inputs[index]!.dispatchEvent(new Event('input', { bubbles: true }))
  }
  form.querySelector<HTMLButtonElement>('button[type="submit"]')!.click()
  await flush()
  expect(request.mock.lastCall![0]).toMatch(/assets\?limit=20&offset=0&filename=speech&sourceLanguage=en&format=wav$/)
  expect(host.querySelector('section.course-split .course-list')?.textContent).not.toContain('speech.mp3')
  button('Audio groups').click()
  await flush()
  button('＋ Create').click()
  await flush()
  const dialog = host.querySelector('[role="dialog"]')!
  expect(dialog.textContent).toContain('speech.wav')
  expect(dialog.textContent).toContain('speech.mp3')
  expect(request.mock.lastCall![0]).toMatch(/assets\?limit=20&offset=0$/)
})

it('displays UTC timestamps and preserves explicit offsets in admin tables', async () => {
  const withoutOffset = '2026-12-14T01:35:00'
  const withOffset = '2026-12-14T09:35:00+08:00'
  await mount(admin, url => {
    if (url.pathname.endsWith('/admin/users')) return ok(page([{ ...member, createdAt: withoutOffset }]))
    if (url.pathname.endsWith('/admin/audit-logs')) return ok(page([{ id: 1, method: 'GET', route: '/api/v1/projects',
      status: 200, durationMs: 5, username: admin.username, createdAt: withOffset }]))
    return ok(page([]))
  })
  button('User management').click()
  await flush()
  const userTime = host.querySelector('time')!
  expect(userTime.dateTime).toBe(`${withoutOffset}Z`)
  const localTime = new Date(withOffset).toLocaleString('en', { timeZoneName: 'short' })
  expect(userTime.textContent).toBe(localTime)

  button('Audit logs').click()
  await flush()
  const auditTime = host.querySelector('time')!
  expect(auditTime.dateTime).toBe(withOffset)
  expect(auditTime.textContent).toBe(localTime)
})

it('offers account actions only for ordinary users and sends combined audit filters', async () => {
  let status = 'ACTIVE'
  const request = await mount(admin, (url, init) => {
    if (url.pathname.endsWith('/projects')) return ok(page([]))
    if (url.pathname.endsWith('/admin/users')) return ok(page([admin, { ...member, status }]))
    if (url.pathname.endsWith('/admin/users/2/status')) {
      status = JSON.parse(String(init?.body)).status
      return ok({ ...member, status })
    }
    if (url.pathname.endsWith('/admin/audit-logs')) return ok(page([]))
    throw new Error(`Unexpected request: ${url}`)
  })
  vi.spyOn(window, 'confirm').mockReturnValue(true)
  button('User management').click()
  await flush()
  const rows = host.querySelectorAll('tbody tr')
  expect(rows[0]?.querySelector('button')).toBeNull()
  const accountForm = [...host.querySelectorAll<HTMLFormElement>('form.course-filters')]
    .find(item => item.querySelectorAll('select').length === 2)!
  fill(accountForm, 'input', 'ordinary')
  fill(accountForm, 'select:nth-of-type(1)', 'USER')
  const selects = accountForm.querySelectorAll('select')
  selects[1]!.value = 'ACTIVE'
  selects[1]!.dispatchEvent(new Event('change', { bubbles: true }))
  button('Search').click()
  await flush()
  expect(request.mock.lastCall![0]).toMatch(/admin\/users\?limit=20&offset=0&username=ordinary&role=USER&status=ACTIVE$/)
  button('Disable').click()
  await flush()
  expect(button('Enable')).toBeDefined()
  expect(request.mock.calls).toContainEqual([expect.stringMatching(/admin\/users\/2\/status$/), expect.objectContaining({
    method: 'PUT',
    body: '{"status":"DISABLED"}',
  })])
  button('Audit logs').click()
  await flush()
  const form = [...host.querySelectorAll<HTMLFormElement>('form.course-filters')].find(item => item.querySelector('input[type="number"]'))!
  fill(form, 'input[type="search"]', 'ordinary')
  fill(form, 'select', 'GET')
  fill(form, 'input[type="number"]', '403')
  button('Search').click()
  await flush()
  expect(request.mock.lastCall![0]).toMatch(/admin\/audit-logs\?limit=20&offset=0&username=ordinary&method=GET&status=403$/)
})
