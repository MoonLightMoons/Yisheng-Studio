<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { displayError, t } from '../i18n'
import { courseRequest, jsonBody } from './api'
import { emptyPage, type Page, type Project, type Workflow } from './types'
import CoursePager from './CoursePager.vue'
import CourseProject from './CourseProject.vue'
import CourseTemplate from './CourseTemplate.vue'
import CanvasDialog from '../components/CanvasDialog.vue'
const props = defineProps<{ admin: boolean }>()
const tab = ref<'projects'|'workflows'>('projects'), selectedProject = ref<Project|null>(null), selectedWorkflow = ref<Workflow|null>(null)
const projects = ref(emptyPage<Project>()), workflows = ref(emptyPage<Workflow>())
const busy = ref(false), error = ref(''), createOpen = ref(false), name = ref(''), description = ref('')
const currentPage = computed(() => tab.value === 'projects' ? projects.value : workflows.value)
async function load(offset = currentPage.value.offset) {
  busy.value = true; error.value = ''
  try {
    if (tab.value === 'projects') projects.value = await courseRequest<Page<Project>>(`/projects?limit=20&offset=${offset}`)
    else workflows.value = await courseRequest<Page<Workflow>>(`/workflows?limit=20&offset=${offset}`)
  } catch(reason) { error.value = displayError(reason) }
  finally { busy.value = false }
}
async function switchTab(next: 'projects'|'workflows') { tab.value = next; await load(0) }
function beginCreate() { name.value = ''; description.value = ''; createOpen.value = true }
async function create() {
  if(busy.value || !name.value.trim()) return
  busy.value = true; error.value = ''
  try {
    const path = tab.value === 'projects' ? '/projects' : '/workflows'
    const result = await courseRequest<Project|Workflow>(path,jsonBody({ name: name.value.trim(), description: description.value }))
    createOpen.value = false
    if(tab.value === 'projects') selectedProject.value = result as Project
    else selectedWorkflow.value = result as Workflow
  } catch(reason) { error.value = displayError(reason) }
  finally { busy.value = false }
}
async function remove(id: string) {
  if(!window.confirm(t('course.confirmDelete'))) return
  busy.value=true;error.value=''
  try { await courseRequest(`/${tab.value}/${encodeURIComponent(id)}`, { method:'DELETE' }); await load() }
  catch(reason) { error.value=displayError(reason) }
  finally { busy.value=false }
}
function closeDetail() { selectedProject.value=null;selectedWorkflow.value=null;void load() }
onMounted(()=>{void load(0)})
</script>
<template>
  <CourseProject v-if="selectedProject" :project="selectedProject" @back="closeDetail" />
  <CourseTemplate v-else-if="selectedWorkflow" :workflow="selectedWorkflow" :admin="admin" @back="closeDetail" />
  <main v-else class="course-content"><div class="course-topline"><h1>{{ t(`course.${tab}`) }}</h1><button v-if="tab === 'projects' || admin" class="primary-button" :disabled="busy" @click="beginCreate">＋ {{ t('course.create') }}</button></div><nav class="course-tabs"><button class="secondary-button" :class="{'is-active':tab==='projects'}" @click="switchTab('projects')">{{ t('course.projects') }}</button><button class="secondary-button" :class="{'is-active':tab==='workflows'}" @click="switchTab('workflows')">{{ t('course.workflows') }}</button></nav><div v-if="error" class="alert" role="alert">{{ error }}<button class="text-button" @click="load()">{{ t('course.retry') }}</button></div><p v-if="busy" role="status">{{ t('course.loading') }}</p><div v-else class="course-grid"><article v-for="item in currentPage.items" :key="item.id" class="course-card"><h2>{{ item.name }}</h2><p>{{ item.description }}</p><div class="course-actions"><button class="primary-button compact-button" @click="tab==='projects' ? selectedProject=item as Project : selectedWorkflow=item as Workflow">{{ t(tab==='projects' ? 'course.details' : admin ? 'course.edit' : 'course.details') }}</button><button v-if="tab==='projects'||admin" class="text-button" @click="remove(item.id)">{{ t('course.delete') }}</button><span class="course-muted">{{ t('course.revision') }} {{ item.revision }}</span></div></article></div><p v-if="!busy && !currentPage.items.length" class="course-muted">{{ t('course.empty') }}</p><CoursePager v-bind="currentPage" :busy="busy" @page="load" /><CanvasDialog :open="createOpen" :title="t('course.create')" @close="createOpen=false"><form class="course-form" @submit.prevent="create"><label>{{ t('course.name') }}<input v-model="name" required maxlength="120" :disabled="busy" /></label><label>{{ t('course.description') }}<textarea v-model="description" maxlength="10000" :disabled="busy" /></label><p v-if="error" class="alert" role="alert">{{ error }}</p><div class="course-actions"><button class="primary-button" :disabled="busy || !name.trim()">{{ t('course.create') }}</button><button class="secondary-button" type="button" :disabled="busy" @click="createOpen=false">{{ t('course.cancel') }}</button></div></form></CanvasDialog></main>
</template>
