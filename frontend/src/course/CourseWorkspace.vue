<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { displayError, t } from '../i18n'
import { courseRequest, jsonBody } from './api'
import { type Project, type Workflow } from './types'
import { useCoursePage } from './useCoursePage'
import CourseFilters from './CourseFilters.vue'
import CoursePager from './CoursePager.vue'
import CourseProject from './CourseProject.vue'
import CourseTemplate from './CourseTemplate.vue'
import CourseAdmin from './CourseAdmin.vue'
import CanvasDialog from '../components/CanvasDialog.vue'

type Catalog = 'projects' | 'workflows'
type Tab = Catalog | 'users' | 'audit'
const props = defineProps<{ admin: boolean }>()
const catalogs = ['projects', 'workflows'] as const
const tab = ref<Tab>('projects')
const selectedProject = ref<Project | null>(null)
const selectedWorkflow = ref<Workflow | null>(null)
const lists = {
  projects: useCoursePage<Project>('/projects'),
  workflows: useCoursePage<Workflow>('/workflows'),
}
const dateFields = [
  { key: 'createdFrom', label: 'course.dateFrom', type: 'date' },
  { key: 'createdTo', label: 'course.dateTo', type: 'date' },
] as const
const fields = {
  projects: [{ key: 'name', label: 'course.name', maxLength: 120 }, ...dateFields],
  workflows: [
    { key: 'name', label: 'course.name', maxLength: 120 },
    { key: 'published', label: 'course.publication', options: [
      { value: 'true', label: 'course.published' },
      { value: 'false', label: 'course.unpublished' },
    ] },
    ...dateFields,
  ],
}
const busy = ref(false), error = ref(''), createOpen = ref(false), name = ref(''), description = ref('')
const canCreate = computed(() => tab.value === 'projects' || (tab.value === 'workflows' && props.admin))

function switchTab(next: Tab) {
  if (busy.value || tab.value === next) return
  if ((next === 'users' || next === 'audit') && !props.admin) return
  error.value = ''
  tab.value = next
  if (next === 'projects' || next === 'workflows') void lists[next].load()
}
watch(() => props.admin, admin => {
  if (!admin && (tab.value === 'users' || tab.value === 'audit')) switchTab('projects')
})
function beginCreate() {
  name.value = ''
  description.value = ''
  error.value = ''
  createOpen.value = true
}
function openItem(catalog: Catalog, item: Project | Workflow) {
  if (catalog === 'projects') selectedProject.value = item
  else selectedWorkflow.value = item as Workflow
}
async function create() {
  if (busy.value || !canCreate.value || !name.value.trim()) return
  const catalog = tab.value as Catalog
  busy.value = true
  error.value = ''
  try {
    const result = await courseRequest<Project | Workflow>(`/${catalog}`, jsonBody({ name: name.value.trim(), description: description.value }))
    createOpen.value = false
    openItem(catalog, result)
  } catch (reason) {
    error.value = displayError(reason)
  } finally {
    busy.value = false
  }
}
async function remove(catalog: Catalog, id: string) {
  if (busy.value || (catalog === 'workflows' && !props.admin) || !window.confirm(t('course.confirmDelete'))) return
  busy.value = true
  error.value = ''
  try {
    await courseRequest(`/${catalog}/${encodeURIComponent(id)}`, { method: 'DELETE' })
    await lists[catalog].load()
  } catch (reason) {
    error.value = displayError(reason)
  } finally {
    busy.value = false
  }
}
function closeDetail() {
  selectedProject.value = null
  selectedWorkflow.value = null
  if (tab.value === 'projects' || tab.value === 'workflows') void lists[tab.value].load()
}
onMounted(() => { void lists.projects.load(0) })
</script>

<template>
  <CourseProject v-if="selectedProject" :project="selectedProject" @back="closeDetail" />
  <CourseTemplate v-else-if="selectedWorkflow" :workflow="selectedWorkflow" :admin="admin" @back="closeDetail" />
  <main v-show="!selectedProject && !selectedWorkflow" class="course-content">
    <div class="course-topline">
      <h1>{{ t(`course.${tab}`) }}</h1>
      <button v-if="canCreate" class="primary-button" :disabled="busy" @click="beginCreate">＋ {{ t('course.create') }}</button>
    </div>
    <nav class="course-tabs">
      <button v-for="item in catalogs" :key="item" class="secondary-button" :class="{ 'is-active': tab === item }"
        :aria-pressed="tab === item" :disabled="busy" @click="switchTab(item)">{{ t(`course.${item}`) }}</button>
      <template v-if="admin">
        <button v-for="item in (['users', 'audit'] as const)" :key="item" class="secondary-button"
          :class="{ 'is-active': tab === item }" :aria-pressed="tab === item" :disabled="busy" @click="switchTab(item)">
          {{ t(`course.${item}`) }}
        </button>
      </template>
    </nav>
    <div v-if="error && !createOpen" class="alert" role="alert">{{ error }}</div>
    <section v-for="catalog in catalogs" v-show="tab === catalog" :key="catalog">
      <CourseFilters :fields="fields[catalog]" :disabled="busy" @search="lists[catalog].search" />
      <div v-if="lists[catalog].error.value" class="alert" role="alert">
        {{ lists[catalog].error.value }}
        <button class="text-button" @click="lists[catalog].load()">{{ t('course.retry') }}</button>
      </div>
      <p v-else-if="lists[catalog].loading.value" role="status">{{ t('course.loading') }}</p>
      <template v-else>
        <div class="course-grid">
          <article v-for="item in lists[catalog].page.value.items" :key="item.id" class="course-card">
            <h2>{{ item.name }}</h2>
            <p v-if="item.description">{{ item.description }}</p>
            <div class="course-actions">
              <button class="primary-button compact-button" :disabled="busy" @click="openItem(catalog, item)">
                {{ t(catalog === 'workflows' && admin ? 'course.edit' : 'course.details') }}
              </button>
              <button v-if="catalog === 'projects' || admin" class="text-button" :disabled="busy"
                @click="remove(catalog, item.id)">{{ t('course.delete') }}</button>
              <span class="course-muted">{{ t('course.revision') }} {{ item.revision }}</span>
              <span v-if="'latestVersion' in item" class="course-tag">
                {{ t(item.latestVersion > 0 ? 'course.published' : 'course.unpublished') }}
              </span>
            </div>
          </article>
        </div>
        <p v-if="!lists[catalog].page.value.items.length" class="course-muted">{{ t('course.empty') }}</p>
      </template>
      <CoursePager v-bind="lists[catalog].page.value" :busy="busy || lists[catalog].loading.value"
        @page="lists[catalog].load" />
    </section>
    <CourseAdmin v-if="admin && (tab === 'users' || tab === 'audit')" :key="tab" :panel="tab" />
    <CanvasDialog :open="createOpen" :title="t('course.create')" @close="!busy && (createOpen = false)">
      <form class="course-form" @submit.prevent="create">
        <label>{{ t('course.name') }}<input v-model="name" required maxlength="120" :disabled="busy" /></label>
        <label>{{ t('course.description') }}<textarea v-model="description" maxlength="10000" :disabled="busy" /></label>
        <p v-if="error" class="alert" role="alert">{{ error }}</p>
        <div class="course-actions">
          <button class="primary-button" :disabled="busy || !name.trim()">{{ t('course.create') }}</button>
          <button class="secondary-button" type="button" :disabled="busy" @click="createOpen = false">{{ t('course.cancel') }}</button>
        </div>
      </form>
    </CanvasDialog>
  </main>
</template>
