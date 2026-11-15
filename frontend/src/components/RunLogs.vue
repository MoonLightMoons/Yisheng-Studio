<script setup lang="ts">
import { computed, ref, toRef, watch } from 'vue'
import { t, hasMessage, displayError, locale } from '../i18n'
import { useRunLogs } from '../composables/runLogs'
import { runRecords } from '../workflow/runRecords'
import { workflowErrorLabel, type WorkflowRun } from '../stores/workflow'
import NodeRunParameters from './NodeRunParameters.vue'
const props = defineProps<{ run: WorkflowRun }>()
const logs = useRunLogs(toRef(props, 'run'))
const { events, page, filters, loading, error, paused, more, details, detailErrors, downloading } = logs
const content = ref(false)
watch(() => [props.run.project_id, props.run.audio_id, props.run.id], () => { content.value = false })
function applyFilter(event: KeyboardEvent) { if (!event.isComposing) (event.target as HTMLInputElement).dispatchEvent(new Event('change', { bubbles: true })) }
const records = computed(() => runRecords(props.run))
function eventLabel(code: string) { const key = `workflow.logEvent_${code.replace(/\./g, '_')}`; return hasMessage(key) ? t(key) : code }
function date(value: string | null) { return value && !Number.isNaN(Date.parse(value)) ? new Intl.DateTimeFormat(locale.value, { timeStyle: 'medium', hour12: false }).format(new Date(value)) : t('workflow.notRecorded') }
function status(value: string, node = false) { const key = `workflow.${node ? 'nodeStatus' : 'runStatus'}_${value}`; return hasMessage(key) ? t(key) : value }
function showDetail(event: Event, seq: number) { if ((event.target as HTMLDetailsElement).open) void logs.detail(seq) }
</script>
<template>
  <section class="run-logs" data-run-logs>
    <div v-if="page?.available !== false" class="run-log-controls">
      <div class="run-log-filters">
        <label><span>{{ t('workflow.logsLevel') }}</span><select v-model="filters.level" data-log-level><option value="">{{ t('workflow.logsAll') }}</option><option v-for="level in ['debug', 'info', 'warning', 'error']" :key="level" :value="level">{{ t(`workflow.logsLevel_${level}`) }}</option></select></label>
        <label><span>{{ t('workflow.logsNode') }}</span><select v-model="filters.node_id" data-log-node><option value="">{{ t('workflow.logsAll') }}</option><option v-for="node in run.nodes" :key="node.node_id" :value="node.node_id">{{ node.node_id }}</option></select></label>
        <label v-for="key in (['stage', 'call_id', 'event'] as const)" :key="key"><span>{{ t(`workflow.logsFilter_${key}`) }}</span><input v-model.lazy="filters[key]" :data-log-filter="key" @keydown.enter="applyFilter" /></label>
      </div>
      <div class="run-log-actions">
        <button type="button" class="secondary-button compact-button" data-log-pause @click="logs.togglePause">{{ t(paused ? 'workflow.logsResume' : 'workflow.logsPause') }}</button>
        <button type="button" class="secondary-button compact-button" data-log-refresh @click="logs.refresh">{{ t('workflow.refresh') }}</button>
        <label v-if="page?.policy?.content_enabled" class="run-log-content"><input v-model="content" type="checkbox" />{{ t('workflow.logsContent') }}</label>
        <button type="button" class="secondary-button compact-button" data-log-download :disabled="!page?.available || downloading" @click="logs.download(content && !!page?.policy?.content_enabled)">{{ t('workflow.logsDownload') }}</button>
      </div>
    </div>
    <p v-if="error" class="workflow-run-error" role="alert">{{ displayError(error) }}</p>
    <p v-if="page?.available && (page.truncated || page.write_error || (page.integrity && !['ok', 'complete'].includes(String(page.integrity))))" class="workflow-run-error" data-log-integrity>{{ t('workflow.logsIncomplete') }} · {{ hasMessage(`workflow.logsIntegrity_${page.integrity}`) ? t(`workflow.logsIntegrity_${page.integrity}`) : page.integrity }}</p>
    <div class="run-log-list">
      <template v-if="page?.available === false">
        <p class="workflow-panel-meta" data-log-legacy>{{ t('workflow.logsLegacy') }}</p>
        <ol class="workflow-records"><li v-for="record in records" :key="record.id" class="workflow-record" :data-record="record.id"><time class="workflow-record-time">{{ date(record.timestamp) }}</time><div><strong>{{ record.nodeId || t('workflow.panelRunScope') }}</strong><span>{{ t(`workflow.${record.labelKey}`) }}<template v-if="record.status"> · {{ status(record.status, !!record.nodeId) }}</template></span><p v-if="record.error" class="workflow-record-error">{{ workflowErrorLabel(record.error) }}</p><NodeRunParameters v-if="record.parameters" :node="record.parameters" /></div></li></ol>
      </template>
      <ol v-else class="run-log-events"><li v-for="entry in events" :key="entry.seq" :data-log-seq="entry.seq"><details @toggle="showDetail($event, entry.seq)"><summary><time>{{ date(entry.timestamp) }}</time><span :class="`log-level is-${entry.level}`">{{ entry.level }}</span><strong>{{ eventLabel(entry.event) }}</strong><small>{{ [entry.node_id, entry.stage, entry.call_id].filter(Boolean).join(' · ') }}</small></summary><p v-if="detailErrors[entry.seq]" role="alert" class="workflow-run-error">{{ displayError(detailErrors[entry.seq]) }}</p><pre v-if="details[entry.seq]">{{ JSON.stringify(details[entry.seq], null, 2) }}</pre><span v-else>{{ t('workflow.logsLoading') }}</span></details></li></ol>
      <p v-if="!events.length && page?.available && !loading" class="workflow-panel-empty">{{ t('workflow.logsEmpty') }}</p>
      <p v-if="loading" role="status">{{ t('workflow.logsLoading') }}</p>
    </div>
    <div v-if="page?.available" class="run-log-footer"><button type="button" class="secondary-button compact-button" data-log-earlier :disabled="!more || loading" @click="logs.earlier">{{ t('workflow.logsEarlier') }}</button><span>{{ t(page.complete ? 'workflow.logsClosed' : paused ? 'workflow.logsPaused' : 'workflow.logsLive') }}</span><span v-if="page.policy">{{ t(page.policy.content_enabled ? 'workflow.logsContentOn' : 'workflow.logsContentOff') }}</span></div>
  </section>
</template>
