<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { t, displayError } from '../i18n'
import { courseRequest, courseDownload, jsonBody } from './api'
import { emptyPage, type Project, type Asset, type AudioGroup, type Page } from './types'
import { useCoursePage } from './useCoursePage'
import CourseFilters from './CourseFilters.vue'
import CoursePager from './CoursePager.vue'
import CourseRun from './CourseRun.vue'
import CanvasDialog from '../components/CanvasDialog.vue'
const props = defineProps<{ project: Project }>()
const emit = defineEmits<{ back: [] }>()
const project = ref({ ...props.project }), tab = ref<'assets'|'groups'|'runs'>('assets')
const groups = ref(emptyPage<AudioGroup>())
const runPanel = ref<InstanceType<typeof CourseRun>|null>(null)
const busy = ref(false), error = ref(''), language = ref(''), pendingFiles = ref<File[]>([])
const groupOpen = ref(false), editingGroup = ref<AudioGroup|null>(null), groupName = ref(''), background = ref(''), mode = ref('independent'), assetIds = ref<string[]>([])
const renaming = ref(false), projectName = ref(project.value.name), description = ref(project.value.description)
const fileInput = ref<HTMLInputElement|null>(null)
const base = `/projects/${encodeURIComponent(props.project.id)}`
const assetList = useCoursePage<Asset>(`${base}/assets`)
const { page: assets, loading: assetsLoading, error: assetsError, load: loadAssets } = assetList
const assetPicker = useCoursePage<Asset>(`${base}/assets`)
const { page: pickerAssets, loading: pickerLoading, error: pickerError, load: loadPicker } = assetPicker
const assetsById = reactive(new Map<string, Asset>())
watch([assets, pickerAssets], pages => {
  for (const page of pages) for (const asset of page.items) assetsById.set(asset.id, asset)
})
const assetFields = [
  { key: 'filename', label: 'course.filename', maxLength: 255 },
  { key: 'sourceLanguage', label: 'course.sourceLanguage', maxLength: 80 },
  { key: 'format', label: 'course.format', maxLength: 255 },
]
const dirty = computed(() => groupOpen.value || renaming.value || pendingFiles.value.length > 0 || !!runPanel.value?.needsLeaveConfirmation())
watch(tab,next=>{if(next==='runs')runPanel.value?.refreshResources()})
let alive = true
function leave() { if(!busy.value && (!dirty.value || window.confirm(t('course.leave')))) emit('back') }
function guard(event: BeforeUnloadEvent) { if(dirty.value || busy.value) { event.preventDefault();event.returnValue='' } }
onMounted(()=>{void loadAssets(0);void loadGroups(0);window.addEventListener('beforeunload',guard)})
onUnmounted(()=>{alive=false;window.removeEventListener('beforeunload',guard)})
async function loadGroups(offset=groups.value.offset) {
  try { const value=await courseRequest<Page<AudioGroup>>(`${base}/audio-groups?limit=20&offset=${offset}`);if(alive)groups.value=value }
  catch(reason){if(alive)error.value=displayError(reason)}
}
async function rename() {
  busy.value=true;error.value=''
  try { project.value=await courseRequest<Project>(base,jsonBody({name:projectName.value.trim(),description:description.value,revision:project.value.revision},'PUT'));renaming.value=false }
  catch(reason){error.value=displayError(reason)}finally{busy.value=false}
}
function choose(event:Event) { pendingFiles.value=Array.from((event.target as HTMLInputElement).files||[]);if(fileInput.value)fileInput.value.value='' }
async function upload() {
  if(busy.value||!language.value.trim()||!pendingFiles.value.length)return
  busy.value=true;error.value=''
  try {
    while(pendingFiles.value.length) {
      const file=pendingFiles.value[0]!,form=new FormData();form.append('file',file);form.append('sourceLanguage',language.value.trim())
      await courseRequest<Asset>(`${base}/assets`,{method:'POST',body:form});pendingFiles.value.shift()
    }
    await loadAssets(0)
  } catch(reason){error.value=displayError(reason)}finally{busy.value=false}
}
async function deleteAsset(asset:Asset) { if(!window.confirm(t('course.confirmDelete')))return;busy.value=true;error.value='';try{await courseRequest(`${base}/assets/${encodeURIComponent(asset.id)}`,{method:'DELETE'});await loadAssets()}catch(reason){error.value=displayError(reason)}finally{busy.value=false} }
async function download(asset:Asset) {try{await courseDownload(`${base}/assets/${encodeURIComponent(asset.id)}/source`,asset.filename)}catch(reason){error.value=displayError(reason)}}
function openGroup(group:AudioGroup|null) {editingGroup.value=group;groupName.value=group?.name||'';background.value=group?.background||'';mode.value=group?.mode||'independent';assetIds.value=[...(group?.assetIds||[])];groupOpen.value=true;void loadPicker(0)}
function toggleAsset(id:string) { assetIds.value=assetIds.value.includes(id)?assetIds.value.filter(value=>value!==id):[...assetIds.value,id] }
function moveAsset(index:number,delta:number){const target=index+delta;if(target<0||target>=assetIds.value.length)return;const items=[...assetIds.value];[items[index],items[target]]=[items[target]!,items[index]!];assetIds.value=items}
async function saveGroup() {
  busy.value=true;error.value=''
  try {
    await courseRequest<AudioGroup>(`${base}/audio-groups${editingGroup.value?`/${encodeURIComponent(editingGroup.value.id)}`:''}`,jsonBody({name:groupName.value.trim(),background:background.value,mode:mode.value,assetIds:assetIds.value,...(editingGroup.value?{revision:editingGroup.value.revision}:{})},editingGroup.value?'PUT':'POST'))
    groupOpen.value=false;await loadGroups()
  }catch(reason){error.value=displayError(reason)}finally{busy.value=false}
}
async function deleteGroup(group:AudioGroup){if(!window.confirm(t('course.confirmDelete')))return;busy.value=true;error.value='';try{await courseRequest(`${base}/audio-groups/${encodeURIComponent(group.id)}`,{method:'DELETE'});await loadGroups()}catch(reason){error.value=displayError(reason)}finally{busy.value=false}}
</script>
<template>
  <main class="course-content"><div class="course-topline"><div class="course-actions"><button class="secondary-button" :disabled="busy" @click="leave">← {{ t('course.back') }}</button><h1>{{ project.name }}</h1></div><button class="text-button" :disabled="busy" @click="renaming=true">{{ t('course.rename') }}</button></div><nav class="course-tabs"><button v-for="item in (['assets','groups','runs'] as const)" :key="item" class="secondary-button" :class="{'is-active':tab===item}" :disabled="busy" @click="tab=item">{{ t(`course.${item}`) }}</button></nav><div v-if="error" class="alert" role="alert">{{ error }}</div>
  <CourseRun ref="runPanel" v-show="tab==='runs'" :project-id="project.id" />
  <section v-show="tab==='assets'" class="course-split"><div>
    <CourseFilters :fields="assetFields" :disabled="busy" @search="assetList.search" />
    <div v-if="assetsError" class="alert" role="alert">{{ assetsError }} <button class="text-button" @click="loadAssets()">{{ t('course.retry') }}</button></div>
    <p v-else-if="assetsLoading" role="status">{{ t('course.loading') }}</p>
    <div v-else class="course-list"><div v-for="asset in assets.items" :key="asset.id" class="course-list-item"><div><strong>{{ asset.filename }}</strong><p class="course-muted">{{ asset.sourceLanguage }} · {{ (asset.size/1024/1024).toFixed(2) }} MB</p></div><div class="course-actions"><button class="text-button" @click="download(asset)">{{ t('course.download') }}</button><button class="text-button" :disabled="busy" @click="deleteAsset(asset)">{{ t('course.delete') }}</button></div></div></div><p v-if="!assetsLoading && !assetsError && !assets.items.length" class="course-muted">{{ t('course.empty') }}</p><CoursePager v-bind="assets" :busy="busy || assetsLoading" @page="loadAssets" /></div><aside class="course-card"><h2>{{ t('course.upload') }}</h2><form @submit.prevent="upload"><label>{{ t('course.sourceLanguage') }}<input v-model="language" maxlength="80" required :disabled="busy" :placeholder="t('course.sourcePlaceholder')" /></label><label>{{ t('course.file') }}<input ref="fileInput" type="file" multiple :disabled="busy" accept="audio/*,.wav,.flac,.mp3,.m4a,.ogg" @change="choose" /></label><p v-for="(file,index) in pendingFiles" :key="index" class="course-muted">{{ file.name }}</p><button class="primary-button" :disabled="busy||!pendingFiles.length||!language.trim()">{{ busy?t('course.loading'):t('course.upload') }}</button><button v-if="pendingFiles.length" class="text-button" type="button" :disabled="busy" @click="pendingFiles=[]">{{ t('course.cancel') }}</button></form></aside></section>
  <section v-if="tab==='groups'"><div class="course-topline"><h2>{{ t('course.groups') }}</h2><button class="primary-button" :disabled="busy" @click="openGroup(null)">＋ {{ t('course.create') }}</button></div><div class="course-grid"><article v-for="group in groups.items" :key="group.id" class="course-card"><h2>{{ group.name }}</h2><p>{{ group.assetIds.length }} · {{ t(`course.${group.mode==='continuous'?'sequential':group.mode}`) }}</p><div class="course-actions"><button class="secondary-button compact-button" @click="openGroup(group)">{{ t('course.edit') }}</button><button class="text-button" :disabled="busy" @click="deleteGroup(group)">{{ t('course.delete') }}</button></div></article></div><p v-if="!groups.items.length" class="course-muted">{{ t('course.empty') }}</p><CoursePager v-bind="groups" :busy="busy" @page="loadGroups" /></section>
  <CanvasDialog :open="renaming" :title="t('course.rename')" @close="!busy&&(renaming=false)"><form class="course-form" @submit.prevent="rename"><label>{{ t('course.name') }}<input v-model="projectName" required maxlength="120" :disabled="busy" /></label><label>{{ t('course.description') }}<textarea v-model="description" maxlength="10000" :disabled="busy" /></label><button class="primary-button" :disabled="busy||!projectName.trim()">{{ t('course.save') }}</button></form></CanvasDialog>
  <CanvasDialog :open="groupOpen" :title="t('course.groups')" @close="!busy&&(groupOpen=false)"><form class="course-form" @submit.prevent="saveGroup"><label>{{ t('course.name') }}<input v-model="groupName" required maxlength="120" :disabled="busy" /></label><label>{{ t('course.mode') }}<select v-model="mode" :disabled="busy"><option value="independent">{{ t('course.independent') }}</option><option value="shared">{{ t('course.shared') }}</option><option value="continuous">{{ t('course.sequential') }}</option></select></label><label>{{ t('course.background') }}<textarea v-model="background" rows="4" maxlength="65536" :disabled="busy" /></label><strong>{{ t('course.assets') }}</strong><p v-if="pickerLoading" role="status">{{ t('course.loading') }}</p><p v-if="pickerError" class="alert" role="alert">{{ pickerError }} <button type="button" class="text-button" @click="loadPicker()">{{ t('course.retry') }}</button></p><label v-for="asset in pickerAssets.items" :key="asset.id" class="course-check"><input type="checkbox" :checked="assetIds.includes(asset.id)" :disabled="busy" @change="toggleAsset(asset.id)" />{{ asset.filename }}</label><CoursePager v-bind="pickerAssets" :busy="busy || pickerLoading" @page="loadPicker" /><div class="course-list"><div v-for="(id,index) in assetIds" :key="id" class="course-list-item"><span>{{ index+1 }}. {{ assetsById.get(id)?.filename||id }}</span><div class="course-actions"><button type="button" class="text-button" :aria-label="t('course.moveUp')" :disabled="busy||index===0" @click="moveAsset(index,-1)">↑</button><button type="button" class="text-button" :aria-label="t('course.moveDown')" :disabled="busy||index===assetIds.length-1" @click="moveAsset(index,1)">↓</button><button type="button" class="text-button" :disabled="busy" @click="toggleAsset(id)">×</button></div></div></div><p v-if="error" class="alert" role="alert">{{ error }}</p><div class="course-actions"><button class="primary-button" :disabled="busy||!groupName.trim()">{{ t('course.save') }}</button><button class="secondary-button" type="button" :disabled="busy" @click="groupOpen=false">{{ t('course.cancel') }}</button></div></form></CanvasDialog></main>
</template>
