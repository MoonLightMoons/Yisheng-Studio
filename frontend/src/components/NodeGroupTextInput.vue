<script setup lang="ts">
import { ref, watch, onBeforeUnmount } from 'vue'
import { API_BASE_URL, parseApiError } from '../api'
import { displayError, hasMessage, locale, t } from '../i18n'
import type { AudioGroupSummary } from '../composables/useProjectMedia'
export interface ResultSelection { audio_id: string; run_id: string; node_id: string; port: string; text_sha256: string }
interface Candidate extends Omit<ResultSelection, 'audio_id'> { node_type?: string; node_label: string; completed_at: string | null; language: string; source_node_id: string | null }
interface Member { audio_id: string; display_name: string; candidates: Candidate[]; reason: string | null; total_runs?: number }
const props = defineProps<{ projectId: string; groups: Record<string, AudioGroupSummary>; groupId: unknown; selections: unknown; locked: boolean }>()
const emit = defineEmits<{ update: [groupId: string, selections: ResultSelection[]] }>()
const memberOffset = ref(0), totalMembers = ref(0), audioOrder = ref<string[]>([])
const members = ref<Member[]>([]), loading = ref(false), error = ref('')
let controller: AbortController | null = null
let generation = 0
const DEFAULT_HISTORY_PAGE_SIZE = 20
const pageSize = ref(DEFAULT_HISTORY_PAGE_SIZE)
const offset = ref(0)
function memberPage(step: number) { memberOffset.value = Math.max(0, memberOffset.value + step * 20); offset.value = 0; void refresh() }
function page(step: number) { offset.value = Math.max(0, offset.value + step * pageSize.value); void refresh() }
function changePageSize(value: string) { const size = Number(value); if (![20, 10, 5, 1].includes(size)) return; pageSize.value = size; offset.value = 0; void refresh() }
function nodeLabel(type: string | undefined, label: string) { const key = `workflow.node_${type}_label`; return type && hasMessage(key) ? t(key) : label }
function candidateLabel(item: Candidate) {
  const date = item.completed_at && !Number.isNaN(Date.parse(item.completed_at)) ? new Intl.DateTimeFormat(locale.value, { dateStyle: 'short', timeStyle: 'short' }).format(new Date(item.completed_at)) : '—'
  return `${nodeLabel(item.node_type, item.node_label || item.node_id)} · ${date} · ${item.run_id.slice(-8)}${item.language ? ' · ' + item.language : ''}`
}
function reasonLabel(reason: string | null) { const key = `workflow.groupReason_${reason}`; return reason && hasMessage(key) ? t(key) : reason || t('workflow.groupResultMissing') }
function selected(audioId: string) { return Array.isArray(props.selections) ? (props.selections as ResultSelection[]).find(item => item.audio_id === audioId) : undefined }
function key(item: Omit<ResultSelection, 'audio_id'>) { return JSON.stringify([item.run_id, item.node_id, item.port, item.text_sha256]) }
async function refresh() {
  controller?.abort(); const ticket = ++generation; members.value = []; error.value = ''; loading.value = false
  if (typeof props.groupId !== 'string' || !props.groupId) return
  const request = new AbortController(); controller = request; loading.value = true
  try {
    const response = await fetch(`${API_BASE_URL}/projects/${encodeURIComponent(props.projectId)}/audio-groups/${encodeURIComponent(props.groupId)}/result-candidates?type_id=transcript&limit=${pageSize.value}&offset=${offset.value}&member_limit=20&member_offset=${memberOffset.value}`, { signal: request.signal })
    if (!response.ok) throw await parseApiError(response)
    const value = await response.json()
    if (!Array.isArray(value.audio_ids) || value.audio_ids.some((id: unknown) => typeof id !== 'string') || new Set(value.audio_ids).size !== value.audio_ids.length || !Number.isInteger(value.total_members) || value.total_members !== value.audio_ids.length || value.group_id !== props.groupId || !Number.isInteger(value.group_revision) || !Array.isArray(value.members) || value.members.some((member: Member) => typeof member.audio_id !== 'string' || typeof member.display_name !== 'string' || !Array.isArray(member.candidates) || member.candidates.some(candidate => !['run_id', 'node_id', 'port', 'text_sha256', 'node_label'].every(field => typeof candidate[field as keyof Candidate] === 'string')))) throw new Error(t('workflow.groupResultsInvalid'))
    if (ticket === generation) { members.value = value.members; totalMembers.value = value.total_members ?? value.members.length; if (Array.isArray(value.audio_ids) && value.audio_ids.every((id: unknown) => typeof id === 'string')) audioOrder.value = value.audio_ids }
  } catch (reason) { if (ticket === generation && !request.signal.aborted) error.value = displayError(reason) }
  finally { if (ticket === generation) loading.value = false }
}
function choose(audioId: string, value: string) {
  if (props.locked) return
  const candidate = members.value.find(member => member.audio_id === audioId)?.candidates.find(item => key(item) === value)
  const refs = Array.isArray(props.selections) ? (props.selections as ResultSelection[]).filter(item => item.audio_id !== audioId).map(item => ({ ...item })) : []
  if (candidate) refs.push({ audio_id: audioId, run_id: candidate.run_id, node_id: candidate.node_id, port: candidate.port, text_sha256: candidate.text_sha256 })
  const order = audioOrder.value.length ? audioOrder.value : members.value.map(member => member.audio_id)
  refs.sort((a, b) => { const left = order.indexOf(a.audio_id), right = order.indexOf(b.audio_id); return (left < 0 ? Number.MAX_SAFE_INTEGER : left) - (right < 0 ? Number.MAX_SAFE_INTEGER : right) })
  emit('update', String(props.groupId), refs)
}
watch(() => [props.projectId, props.groupId], () => { offset.value = 0; memberOffset.value = 0; audioOrder.value = []; void refresh() }, { immediate: true })
onBeforeUnmount(() => { generation++; controller?.abort() })
</script>
<template><div class="node-group-text-input" @pointerdown.stop @click.stop @dblclick.stop @keydown.stop @keyup.stop @wheel.stop>
  <label class="node-config-row in-node-field"><span class="node-config-label">{{ t('media.group') }}</span><select class="node-field-control" :title="typeof groupId === 'string' ? groups[groupId]?.name || groupId : ''" :value="groupId || ''" :disabled="locked" data-result-group @change="emit('update', ($event.target as HTMLSelectElement).value, [])"><option value="">{{ t('media.chooseGroup') }}</option><option v-for="group in groups" :key="group.id" :value="group.id">{{ group.name }}</option><option v-if="groupId && !groups[String(groupId)]" :value="String(groupId)">{{ groupId }}</option></select></label>
  <div class="node-result-summary"><small v-if="groupId && !error">{{ t('workflow.groupResultsSelected', { count: Array.isArray(selections) ? selections.length : 0, total: totalMembers }) }}</small>
  <button type="button" class="text-button" :disabled="loading || !groupId" @click="refresh">{{ t('workflow.refresh') }}</button></div>
  <div v-if="totalMembers > 20" class="node-group-actions"><button type="button" class="text-button" :disabled="loading || memberOffset === 0" @click="memberPage(-1)">{{ t('workflow.groupMembersPrevious') }}</button><span>{{ memberOffset + 1 }}–{{ Math.min(memberOffset + 20, totalMembers) }} / {{ totalMembers }}</span><button type="button" class="text-button" :disabled="loading || memberOffset + 20 >= totalMembers" @click="memberPage(1)">{{ t('workflow.groupMembersNext') }}</button></div>
  <label v-if="groupId" class="node-config-row in-node-field"><span class="node-config-label">{{ t('workflow.groupResultsPageSize') }}</span><select class="node-field-control" data-result-page-size :value="pageSize" :disabled="loading" @change="changePageSize(($event.target as HTMLSelectElement).value)"><option v-for="size in [20, 10, 5, 1]" :key="size" :value="size">{{ size }}</option></select></label>
  <div v-if="groupId" class="node-group-actions"><button type="button" class="text-button" :disabled="loading || offset === 0" @click="page(-1)">{{ t('workflow.groupResultsPrevious') }}</button><span>{{ offset + 1 }}–{{ offset + pageSize }}</span><button type="button" class="text-button" :disabled="loading || !members.some(member => (member.total_runs || 0) > offset + pageSize)" @click="page(1)">{{ t('workflow.groupResultsNext') }}</button></div>
  <p v-if="loading" role="status">{{ t('workflow.loadingRun') }}</p><p v-if="error" role="alert">{{ error }}</p>
  <div class="node-result-members"><label v-for="member in members" :key="member.audio_id" class="node-result-member node-config-row"><span class="node-result-name node-config-label" :title="member.display_name">{{ member.display_name }}</span><select class="node-field-control" :title="selected(member.audio_id) ? `${selected(member.audio_id)!.run_id} / ${selected(member.audio_id)!.node_id}` : member.display_name" :data-result-audio="member.audio_id" :disabled="locked || loading" :value="selected(member.audio_id) ? key(selected(member.audio_id)!) : ''" @change="choose(member.audio_id, ($event.target as HTMLSelectElement).value)"><option value="">{{ t('workflow.groupResultChoose') }}</option><option v-for="item in member.candidates" :key="key(item)" :value="key(item)" :title="`${item.run_id} / ${item.node_id} / ${item.port}`">{{ candidateLabel(item) }}</option><option v-if="selected(member.audio_id) && !member.candidates.some(item => key(item) === key(selected(member.audio_id)!))" :value="key(selected(member.audio_id)!)">{{ t('workflow.groupResultUnavailable') }} · {{ selected(member.audio_id)!.run_id }} / {{ selected(member.audio_id)!.node_id }}</option></select><small v-if="!member.candidates.length || !selected(member.audio_id)" class="node-field-error">{{ reasonLabel(member.reason) }} · {{ member.audio_id }}</small></label></div>
</div></template>
