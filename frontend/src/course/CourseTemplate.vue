<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { t, displayError } from '../i18n'
import { courseRequest, jsonBody } from './api'
import { templateEditor } from './editor'
import { emptyPage, type Workflow, type Version, type Page } from './types'
import WorkflowEditor from '../components/WorkflowEditor.vue'
import CoursePager from './CoursePager.vue'
import { useWorkflowStore } from '../stores/workflow'
const props=defineProps<{workflow:Workflow;admin:boolean}>()
const emit=defineEmits<{back:[]}>()
const workflow=ref({...props.workflow}),versions=ref(emptyPage<Version>()),selected=ref<Version|null>(null),draft=ref(props.admin),error=ref(''),busy=ref(false),editorKey=ref(0)
const store=useWorkflowStore()
const service=computed(()=>draft.value?templateEditor(props.workflow.id,props.admin):selected.value?templateEditor(props.workflow.id,false,selected.value):null)
const base=`/workflows/${encodeURIComponent(props.workflow.id)}`
async function loadVersions(offset=versions.value.offset){try{versions.value=await courseRequest<Page<Version>>(`${base}/versions?limit=20&offset=${offset}`);if(!props.admin&&!selected.value)selected.value=versions.value.items[0]||null}catch(reason){error.value=displayError(reason)}}
function leave(){if(!busy.value&&(!store.dirty||window.confirm(t('course.leave'))))emit('back')}
async function chooseVersion(value:string){if(store.dirty&&!window.confirm(t('course.leave')))return;draft.value=value==='draft';selected.value=versions.value.items.find(item=>String(item.version)===value)||null;editorKey.value++}
async function publish(){if(busy.value||store.dirty||!props.admin)return;busy.value=true;error.value='';try{workflow.value=await courseRequest<Workflow>(base);await courseRequest<Version>(`${base}/publish`,jsonBody({revision:workflow.value.revision}));await loadVersions(0)}catch(reason){error.value=displayError(reason)}finally{busy.value=false}}
onMounted(()=>{void loadVersions(0)})
</script>
<template><main class="course-content"><div class="course-topline"><div class="course-actions"><button class="secondary-button" :disabled="busy" @click="leave">← {{ t('course.back') }}</button><h1>{{ workflow.name }}</h1><span v-if="!draft" class="course-tag">{{ t('course.readonly') }}</span></div><div class="course-actions"><label class="visually-hidden" for="course-template-version">{{ t('course.version') }}</label><select id="course-template-version" :value="draft?'draft':String(selected?.version||'')" :disabled="busy" @change="chooseVersion(($event.target as HTMLSelectElement).value)"><option v-if="admin" value="draft">{{ t('course.draft') }}</option><option v-for="version in versions.items" :key="version.version" :value="String(version.version)">{{ t('course.version') }} {{ version.version }}</option></select><button v-if="admin&&draft" class="primary-button" :disabled="busy||store.dirty||!store.document||store.saving" @click="publish">{{ t('course.publish') }}</button></div></div><p v-if="error" class="alert" role="alert">{{ error }}</p><CoursePager v-bind="versions" :busy="busy" @page="loadVersions" /><div v-if="service" :key="editorKey" class="course-workflow"><WorkflowEditor :project-id="workflow.id" :audio-id="null" audio-name="" :editor-service="service" /></div><p v-else class="course-muted">{{ t('course.noPublished') }}</p></main></template>
