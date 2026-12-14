<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { t, displayError, hasMessage } from '../i18n'
import { courseRequest, courseDownload, jsonBody } from './api'
import { emptyPage, type Page, type Workflow, type Version, type AudioGroup, type Execution, type Asset } from './types'
import { templateEditor } from './editor'
import { bindingFields, completeBindings } from './bindings'
import { useExecutionItems, type ExecutionItem } from './useExecutionItems'
import { useExecutionHistory } from './useExecutionHistory'
import { useCourseLogs } from './useCourseLogs'
import WorkflowEditor from '../components/WorkflowEditor.vue'
import CourseFilters from './CourseFilters.vue'
import CoursePager from './CoursePager.vue'
import AgentRunReport from '../components/AgentRunReport.vue'
import type { WorkflowRun } from '../stores/workflow'
const props=defineProps<{projectId:string}>()
const workflows=ref(emptyPage<Workflow>()),versions=ref(emptyPage<Version>()),groups=ref(emptyPage<AudioGroup>())
const assets=ref(emptyPage<Asset>())
const workflowId=ref(''),version=ref<Version|null>(null),bindings=ref<Record<string,Record<string,string>>>({}),detail=ref<Execution|null>(null),error=ref(''),busy=ref(false)
const run=ref<WorkflowRun|null>(null),runPath=ref('')
const runLogs=useCourseLogs(reason=>{error.value=displayError(reason)})
const {page:logs,loading:logsLoading}=runLogs
const pending=ref<{workflowId:string;version:number;bindings:Record<string,Record<string,string>>;requestId:string}|null>(null)
const base=`/projects/${encodeURIComponent(props.projectId)}/executions`
const historyError = ref('')
const executionHistory = useExecutionHistory(base, reason => { historyError.value = displayError(reason) })
const historyFields = [
  { key: 'workflowName', label: 'course.workflowName', maxLength: 120 },
  { key: 'status', label: 'course.status', options: [
    ...['pending', 'SUBMITTING', 'SUBMISSION_UNKNOWN', 'SUBMITTED'].map(value => ({ value, label: `course.execution_${value}` })),
    ...['queued', 'running', 'cancelling', 'completed', 'failed', 'partial', 'cancelled', 'interrupted', 'blocked']
      .map(value => ({ value, label: `batch.status_${value}` })),
  ] },
  { key: 'createdFrom', label: 'course.dateFrom', type: 'date' as const },
  { key: 'createdTo', label: 'course.dateTo', type: 'date' as const },
]
const {page:history,loading:historyLoading}=executionHistory
const executionItems=useExecutionItems(base,reason=>{error.value=displayError(reason)})
const {page:itemsPage,loading:itemsLoading}=executionItems
const service=computed(()=>version.value?templateEditor(workflowId.value,false,version.value):null)
const active=computed(()=>detail.value&&!['completed','failed','partial','cancelled','interrupted','blocked'].includes(detail.value.status))
const resourceFields=computed(()=>version.value?bindingFields(version.value):{fields:[],unsupported:[]})
const canRun=computed(()=>version.value&&!resourceFields.value.unsupported.length&&completeBindings(resourceFields.value.fields,bindings.value)&&!busy.value&&!pending.value)
function bindingValue(nodeId:string,key:string){return bindings.value[nodeId]?.[key]||''}
function bind(nodeId:string,key:string,value:string){bindings.value={...bindings.value,[nodeId]:{...bindings.value[nodeId],[key]:value}}}

let alive=true,timer:ReturnType<typeof setTimeout>|undefined,selection=0,runSelection=0,executionSelection=0,detailRequest=0
function status(value:string){const key=`batch.status_${value}`;return hasMessage(key)?t(key):hasMessage(`course.execution_${value}`)?t(`course.execution_${value}`):value}
async function loadWorkflows(offset=0){try{const value=await courseRequest<Page<Workflow>>(`/workflows?limit=20&offset=${offset}`);if(alive)workflows.value=value}catch(reason){if(alive)error.value=displayError(reason)}}
async function loadAssets(offset=0){try{const value=await courseRequest<Page<Asset>>(`/projects/${encodeURIComponent(props.projectId)}/assets?limit=200&offset=${offset}`);if(alive)assets.value=value}catch(reason){if(alive)error.value=displayError(reason)}}
async function loadGroups(offset=0){try{const value=await courseRequest<Page<AudioGroup>>(`/projects/${encodeURIComponent(props.projectId)}/audio-groups?limit=200&offset=${offset}`);if(alive)groups.value=value}catch(reason){if(alive)error.value=displayError(reason)}}
function loadHistory(offset?: number) {
  historyError.value = ''
  return executionHistory.load(offset)
}
async function chooseWorkflow(id:string){const ticket=++selection;workflowId.value=id;version.value=null;bindings.value={};versions.value=emptyPage();if(!id)return;try{const value=await courseRequest<Page<Version>>(`/workflows/${encodeURIComponent(id)}/versions?limit=20&offset=0`);if(alive&&ticket===selection){versions.value=value;version.value=value.items[0]||null}}catch(reason){if(ticket===selection)error.value=displayError(reason)}}
async function loadVersions(offset:number){if(!workflowId.value)return;try{versions.value=await courseRequest<Page<Version>>(`/workflows/${encodeURIComponent(workflowId.value)}/versions?limit=20&offset=${offset}`)}catch(reason){error.value=displayError(reason)}}
function chooseVersion(value:string){version.value=versions.value.items.find(item=>String(item.version)===value)||null;bindings.value={}}
async function start(){if(!canRun.value||!version.value)return;pending.value={workflowId:workflowId.value,version:version.value.version,bindings:JSON.parse(JSON.stringify(bindings.value)),requestId:crypto.randomUUID()};await submitPending()}
async function submitPending(){if(!pending.value||busy.value)return;busy.value=true;error.value='';try{const result=await courseRequest<Execution>(base,jsonBody(pending.value));if(!alive)return;selectExecution(result);executionHistory.sync(result);if(result.status!=='SUBMISSION_UNKNOWN'&&result.status!=='SUBMITTING')pending.value=null;await loadHistory(0);await refresh()}catch(reason){if(alive){error.value=displayError(reason);const status=(reason as {status?:number})?.status;if(status&&[400,403,404,409,413,415,422].includes(status))pending.value=null}}finally{if(alive)busy.value=false}}
function selectExecution(item:Execution){executionSelection++;detailRequest++;runSelection++;detail.value=item;run.value=null;runLogs.select('');runPath.value='';executionItems.select(item.id)}
async function openExecution(item:Execution){selectExecution(item);await refresh()}
async function refresh(){
  if(timer)clearTimeout(timer)
  const id=detail.value?.id,ticket=executionSelection,request=++detailRequest
  if(!id)return
  try{
    const result=await courseRequest<Execution>(`${base}/${encodeURIComponent(id)}`)
    if(!alive||detail.value?.id!==id||ticket!==executionSelection||request!==detailRequest)return
    detail.value=result;executionHistory.sync(result)
    if(pending.value?.requestId===id&&!['SUBMISSION_UNKNOWN','SUBMITTING'].includes(result.status))pending.value=null
    await executionItems.load()
  }catch(reason){if(alive&&ticket===executionSelection&&request===detailRequest)error.value=displayError(reason)}
  finally{if(alive&&ticket===executionSelection&&request===detailRequest&&active.value)timer=setTimeout(()=>void refresh(),2500)}
}
async function cancel(){
  if(!detail.value||busy.value)return
  const id=detail.value.id,ticket=executionSelection,request=++detailRequest
  if(timer)clearTimeout(timer)
  busy.value=true;error.value=''
  try{
    const value=await courseRequest<Execution>(`${base}/${encodeURIComponent(id)}/cancel`,jsonBody({}))
    if(!alive||ticket!==executionSelection||request!==detailRequest)return
    detail.value=value;executionHistory.sync(value);await refresh()
  }catch(reason){if(alive&&ticket===executionSelection&&request===detailRequest)error.value=displayError(reason)}
  finally{if(alive)busy.value=false}
}
async function openRun(item:ExecutionItem){if(!detail.value||!item.run_id)return;const ticket=++runSelection;run.value=null;runLogs.select('');runPath.value=`${base}/${encodeURIComponent(detail.value.id)}/audios/${encodeURIComponent(item.audio_id)}/runs/${encodeURIComponent(item.run_id)}`;runLogs.select(runPath.value);try{const value=await courseRequest<WorkflowRun>(runPath.value);if(alive&&ticket===runSelection)run.value=value}catch(reason){if(alive&&ticket===runSelection)error.value=displayError(reason)}}

async function downloadOutput(nodeId:string,filename:string){try{await courseDownload(`${runPath.value}/outputs/${encodeURIComponent(nodeId)}`,filename)}catch(reason){error.value=displayError(reason)}}
async function downloadZip(){if(!detail.value)return;try{await courseDownload(`${base}/${encodeURIComponent(detail.value.id)}/download`,`${detail.value.id}.zip`)}catch(reason){error.value=displayError(reason)}}
defineExpose({needsLeaveConfirmation:()=>!!pending.value||busy.value,refreshResources:()=>{void loadGroups();void loadAssets()}})
onMounted(()=>{void loadWorkflows();void loadGroups();void loadAssets();void loadHistory(0)})
onUnmounted(()=>{alive=false;selection++;runSelection++;executionSelection++;executionItems.dispose();executionHistory.dispose();runLogs.dispose();if(timer)clearTimeout(timer)})
</script>
<template><section><div v-if="error" class="alert" role="alert">{{ error }}</div><div class="course-split"><section class="course-card"><h2>{{ t('course.runConfiguration') }}</h2><div class="course-binding"><label>{{ t('course.chooseWorkflow') }}<select :value="workflowId" :disabled="busy||!!pending" @change="chooseWorkflow(($event.target as HTMLSelectElement).value)"><option value="">—</option><option v-for="item in workflows.items.filter(item=>item.latestVersion>0)" :key="item.id" :value="item.id">{{ item.name }}</option></select></label><CoursePager v-bind="workflows" :busy="busy" @page="loadWorkflows" /><label v-if="workflowId">{{ t('course.chooseVersion') }}<select :value="String(version?.version||'')" :disabled="busy||!!pending" @change="chooseVersion(($event.target as HTMLSelectElement).value)"><option value="">—</option><option v-for="item in versions.items" :key="item.version" :value="String(item.version)">{{ t('course.version') }} {{ item.version }}</option></select></label><CoursePager v-bind="versions" :busy="busy" @page="loadVersions" /><template v-if="version"><label v-for="field in resourceFields.fields" :key="`${field.nodeId}:${field.key}`">{{ field.label }}<select :value="bindingValue(field.nodeId,field.key)" :disabled="busy||!!pending" @change="bind(field.nodeId,field.key,($event.target as HTMLSelectElement).value)"><option value="">{{ t(field.resource==='group'?'course.chooseGroup':'course.chooseAudio') }}</option><template v-if="field.resource==='group'"><option v-for="group in groups.items" :key="group.id" :value="group.id">{{ group.name }} · {{ group.assetIds.length }}</option></template><template v-else><option v-for="asset in assets.items" :key="asset.id" :value="asset.id">{{ asset.filename }}</option></template></select></label><p v-for="binding in resourceFields.unsupported" :key="`${binding.node_id}:${binding.kind}`" class="alert" role="alert">{{ t('course.unsupportedBinding',{node:binding.node_id}) }}</p><CoursePager v-bind="groups" :busy="busy" @page="loadGroups" /><CoursePager v-bind="assets" :busy="busy" @page="loadAssets" /></template><button class="primary-button" :disabled="!canRun" @click="start">{{ busy?t('course.loading'):t('course.run') }}</button><div v-if="pending" role="status"><p>{{ t('course.runPending') }}</p><p class="course-muted">{{ t('course.requestId') }}: {{ pending.requestId }}</p><button class="secondary-button" :disabled="busy" @click="submitPending">{{ t('course.runRetry') }}</button></div></div></section><aside class="course-card"><div class="course-panel-title"><h2>{{ t('course.runs') }}</h2><button class="text-button" @click="loadHistory()">{{ t('course.refresh') }}</button></div><CourseFilters :fields="historyFields" @search="historyError = ''; executionHistory.search($event)" />
    <p v-if="historyError" class="alert" role="alert">{{ historyError }}</p>
    <p v-else-if="historyLoading" role="status">{{ t('course.loading') }}</p>
    <div v-else class="course-list"><button v-for="item in history.items" :key="item.id" class="secondary-button course-history-button" @click="openExecution(item)"><strong>{{ workflows.items.find(workflow => workflow.id === item.workflowId)?.name || item.workflowId }}</strong><span>{{ t('course.version') }} {{ item.version }} · {{ status(item.status) }}</span><small>{{ item.createdAt }}</small></button></div><p v-if="!historyLoading && !historyError && !history.items.length" class="course-muted">{{ t('course.empty') }}</p><CoursePager v-bind="history" :busy="historyLoading" @page="loadHistory" /></aside></div><div v-if="service" :key="`${workflowId}:${version?.version}`" class="course-workflow"><WorkflowEditor :project-id="workflowId" :audio-id="null" audio-name="" :editor-service="service" /></div><section v-if="detail" class="course-section course-card"><div class="course-topline"><h2>{{ t('course.runDetails') }} · {{ status(detail.status) }}</h2><div class="course-actions"><button class="secondary-button" @click="refresh">{{ t('course.refresh') }}</button><button v-if="active" class="secondary-button" :disabled="busy" @click="cancel">{{ t('course.cancelRun') }}</button><button class="primary-button" @click="downloadZip">{{ t('course.zip') }}</button></div></div><p class="course-muted">{{ detail.id }}</p><div class="course-list"><div v-for="item in itemsPage.items" :key="`${item.index}:${item.audio_id}`" class="course-list-item"><span>{{ item.audio_name }} · {{ status(item.status) }}</span><button class="text-button" :disabled="!item.run_id" @click="openRun(item)">{{ t('course.details') }}</button></div></div><CoursePager v-bind="itemsPage" :busy="itemsLoading" @page="executionItems.load" /><section v-if="run" class="course-section"><h3>{{ t('course.status') }} · {{ status(run.status) }}</h3><p v-if="run.error" class="alert">{{ run.error.message }}</p><div v-for="node in run.nodes" :key="node.node_id" class="course-section"><strong>{{ node.node_id }} · {{ status(node.status) }}</strong><p v-if="node.error" class="alert">{{ node.error.message }}</p><AgentRunReport v-if="node.agent_report" :report="node.agent_report" /><button v-if="node.artifact" class="secondary-button compact-button" @click="downloadOutput(node.node_id,node.artifact.filename)">{{ t('course.download') }} · {{ node.artifact.filename }}</button></div><div class="course-actions course-section"><button class="secondary-button" :disabled="logsLoading" @click="runLogs.load(true)">{{ t(logs?'course.logsFirst':'course.logs') }}</button><button v-if="logs" class="secondary-button" :disabled="logsLoading||!logs.has_more||logs.next_after_seq===null" @click="runLogs.load()">{{ t('course.next') }}</button><span v-if="logsLoading" role="status">{{ t('course.loading') }}</span><span v-if="logs" class="course-muted" role="status">{{ t('course.logsRange',{first:logs.events[0]?.seq||0,last:logs.events[logs.events.length-1]?.seq||0}) }} · {{ t(!logs.available?'course.unavailable':logs.has_more?'course.logsMore':'course.logsEnd') }}</span></div><pre v-if="logs">{{ JSON.stringify(logs.events,null,2) }}</pre></section></section></section></template>
