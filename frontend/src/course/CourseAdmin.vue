<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { displayError, locale, t } from '../i18n'
import { courseRequest, courseUser, jsonBody, type CourseUser } from './api'
import { useCoursePage } from './useCoursePage'
import CourseFilters from './CourseFilters.vue'
import CoursePager from './CoursePager.vue'

type AdminUser = CourseUser & { createdAt: string }
interface AuditRecord {
  id: number
  userId: number | null
  username: string | null
  method: string
  route: string
  status: number
  durationMs: number
  createdAt: string
}

const props = defineProps<{ panel: 'users' | 'audit' }>()
const accounts = useCoursePage<AdminUser>('/admin/users')
const audits = useCoursePage<AuditRecord>('/admin/audit-logs')
const list = props.panel === 'users' ? accounts : audits
const { loading, error } = list
const busy = ref(false)
const actionError = ref('')
const notice = ref('')
let alive = true

const username = { key: 'username', label: 'course.username', maxLength: 32 }
const fields = props.panel === 'users' ? [
  username,
  { key: 'role', label: 'course.role', options: [
    { value: 'USER', label: 'course.user' },
    { value: 'ADMIN', label: 'course.admin' },
  ] },
  { key: 'status', label: 'course.status', options: [
    { value: 'ACTIVE', label: 'course.accountActive' },
    { value: 'DISABLED', label: 'course.accountDisabled' },
  ] },
] : [
  username,
  { key: 'method', label: 'course.httpMethod', options: ['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD']
    .map(value => ({ value, label: value })) },
  { key: 'status', label: 'course.httpStatus', type: 'number' as const, min: 100, max: 599 },
]

function canChange(account: AdminUser) {
  const viewer = courseUser.value
  return viewer?.role === 'ADMIN' && viewer.id !== account.id && account.role === 'USER'
}
async function changeStatus(account: AdminUser) {
  if (busy.value || !canChange(account)) return
  const status = account.status === 'ACTIVE' ? 'DISABLED' : 'ACTIVE'
  if (!window.confirm(t(status === 'DISABLED' ? 'course.confirmDisable' : 'course.confirmEnable', { username: account.username }))) return
  busy.value = true
  actionError.value = ''
  notice.value = ''
  try {
    await courseRequest(`/admin/users/${encodeURIComponent(account.id)}/status`, jsonBody({ status }, 'PUT'))
    if (!alive) return
    notice.value = account.username
    await accounts.load()
  } catch (reason) {
    if (alive) actionError.value = displayError(reason)
  } finally {
    if (alive) busy.value = false
  }
}
function auditTimestamp(value: string) {
  // Java sends UTC LocalDateTime values without an offset.
  return /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/.test(value) ? `${value}Z` : value
}
function formatTime(value: string) {
  const date = new Date(auditTimestamp(value))
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString(locale.value, { timeZoneName: 'short' })
}
onMounted(() => {
  if (courseUser.value?.role === 'ADMIN') void list.load()
})
onUnmounted(() => { alive = false })
</script>

<template>
  <section v-if="courseUser?.role === 'ADMIN'">
    <CourseFilters :fields="fields" :disabled="busy" @search="list.search" />
    <p v-if="actionError" class="alert" role="alert">{{ actionError }}</p>
    <p v-if="notice" role="status">{{ t('course.accountUpdated', { username: notice }) }}</p>
    <div v-if="error" class="alert" role="alert">
      {{ error }} <button class="text-button" @click="list.load()">{{ t('course.retry') }}</button>
    </div>
    <p v-else-if="loading" role="status">{{ t('course.loading') }}</p>
    <p v-else-if="!list.page.value.items.length" class="course-muted">{{ t('course.empty') }}</p>
    <div v-else class="course-table-wrap" tabindex="0" role="region" :aria-label="t(`course.${panel}`)">
      <table v-if="panel === 'users'" class="course-table">
        <thead><tr>
          <th scope="col">{{ t('course.username') }}</th>
          <th scope="col">{{ t('course.displayName') }}</th>
          <th scope="col">{{ t('course.role') }}</th>
          <th scope="col">{{ t('course.status') }}</th>
          <th scope="col">{{ t('course.createdAt') }}</th>
          <th scope="col">{{ t('course.actions') }}</th>
        </tr></thead>
        <tbody><tr v-for="account in accounts.page.value.items" :key="account.id">
          <th scope="row">{{ account.username }}</th>
          <td>{{ account.displayName || '—' }}</td>
          <td>{{ t(account.role === 'ADMIN' ? 'course.admin' : 'course.user') }}</td>
          <td>
            <span class="course-tag" :class="{ 'course-tag-neutral': account.status === 'DISABLED' }">
              {{ t(account.status === 'ACTIVE' ? 'course.accountActive' : 'course.accountDisabled') }}
            </span>
          </td>
          <td><time :datetime="auditTimestamp(account.createdAt)">{{ formatTime(account.createdAt) }}</time></td>
          <td>
            <button v-if="canChange(account)" class="secondary-button compact-button" :disabled="busy" @click="changeStatus(account)">
              {{ t(account.status === 'ACTIVE' ? 'course.disableAccount' : 'course.enableAccount') }}
            </button>
            <span v-else>—</span>
          </td>
        </tr></tbody>
      </table>
      <table v-else class="course-table">
        <thead><tr>
          <th scope="col">{{ t('course.createdAt') }}</th>
          <th scope="col">{{ t('course.username') }}</th>
          <th scope="col">{{ t('course.httpMethod') }}</th>
          <th scope="col">{{ t('course.route') }}</th>
          <th scope="col">{{ t('course.httpStatus') }}</th>
          <th scope="col">{{ t('course.duration') }}</th>
        </tr></thead>
        <tbody><tr v-for="record in audits.page.value.items" :key="record.id">
          <td><time :datetime="auditTimestamp(record.createdAt)">{{ formatTime(record.createdAt) }}</time></td>
          <td>{{ record.username ?? t('course.anonymous') }}</td>
          <td><code>{{ record.method }}</code></td>
          <td><code>{{ record.route }}</code></td>
          <td>{{ record.status }}</td>
          <td>{{ t('course.durationMs', { ms: record.durationMs }) }}</td>
        </tr></tbody>
      </table>
    </div>
    <CoursePager v-bind="list.page.value" :busy="busy || loading" @page="list.load" />
  </section>
</template>

<style scoped>
.course-table-wrap { overflow: auto; border: 1px solid #dde2d3; border-radius: 12px; background: #fffffa; }
.course-table { border-collapse: collapse; width: 100%; font-size: 13px; text-align: left; }
.course-table thead { background: #eef1e8; color: #394a33; }
.course-table th, .course-table td { padding: 12px 14px; vertical-align: middle; }
.course-table td { overflow-wrap: anywhere; }
.course-table tbody tr + tr { border-top: 1px solid #e0e4d8; }
.course-table .course-tag, .course-table button { white-space: nowrap; }
.course-tag-neutral { color: #5b5f56; background: #eceee8; }
</style>
