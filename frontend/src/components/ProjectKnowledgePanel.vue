<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { displayError, hasMessage, locale, message, t } from '../i18n'
import KnowledgePicker from './KnowledgePicker.vue'
import { itemStatus, knowledgeBase, knowledgeRequest, readBranches, readKnowledgeVersion, readKnowledgeSummary, type KnowledgeBranch, type KnowledgeVersion, type KnowledgeVersionSummary } from '../workflow/knowledge'
const props = withDefaults(defineProps<{ projectId: string; groupId: string; branchId?: string; versionId?: string; locked?: boolean; baseline?: boolean; suspended?: boolean }>(), { branchId: '', versionId: '', baseline: false })
const emit = defineEmits<{ choose: [branchId: string, versionId: string] }>()
const branches = ref<KnowledgeBranch[]>([]), versions = ref<KnowledgeVersionSummary[]>([]), detail = ref<KnowledgeVersion | null>(null)
const branchOffset = ref(0), branchTotal = ref(0)
const selectedBranch = ref(props.branchId), selectedVersion = ref(props.versionId), error = ref<unknown>(''), loading = ref(false), creating = ref(false), name = ref(''), offset = ref(0), total = ref(0), expanded = ref(false), filter = ref('all')
let controller: AbortController | null = null, generation = 0
const base = computed(() => knowledgeBase(props.projectId, props.groupId))
const blocked = computed(() => !!props.locked || !!props.suspended)
const branchOptions = computed(() => branches.value.map(item => ({ value: item.id, label: item.name })))
function kind(value: string) { const key = `workflow.knowledgeKind_${value}`; return hasMessage(key) ? t(key) : value }
function date(value: string) { return Number.isNaN(Date.parse(value)) ? value : new Intl.DateTimeFormat(locale.value, { dateStyle: 'short', timeStyle: 'short' }).format(new Date(value)) }
const versionOptions = computed(() => versions.value.map(item => ({ value: item.id, label: `${date(item.created_at)} · ${item.item_count} · ${item.id.slice(-8)}` })))
const items = computed(() => (detail.value?.items || []).filter(item => filter.value === 'all' || itemStatus(item, detail.value!.items) === filter.value))
async function refresh() {
  controller?.abort(); const ticket = ++generation; const request = new AbortController(); controller = request
  creating.value = false; loading.value = false; error.value = ''; detail.value = null; branches.value = []; versions.value = []; total.value = 0
  if (!props.groupId || props.suspended) return
  loading.value = true
  try {
    const branchPage = await knowledgeRequest<unknown>(`${base.value}/branches?limit=20&offset=${branchOffset.value}`, request.signal)
    const nextBranches = readBranches(branchPage, props.groupId)
    if (ticket !== generation) return
    branches.value = nextBranches; branchTotal.value = (branchPage as { total: number }).total
    if (!selectedBranch.value) return
    const path = `${base.value}/branches/${encodeURIComponent(selectedBranch.value)}/versions`
    const page = await knowledgeRequest<{ items: unknown[]; total: number }>(`${path}?limit=20&offset=${offset.value}`, request.signal)
    if (!Array.isArray(page.items) || !Number.isInteger(page.total) || page.total < 0) throw message('workflow.error_KNOWLEDGE_RESPONSE_INVALID')
    const nextVersions = page.items.map(item => readKnowledgeSummary(item, props.groupId, selectedBranch.value))
    if (ticket !== generation) return
    versions.value = nextVersions; total.value = page.total
    if (!selectedVersion.value) return
    const value = await knowledgeRequest<unknown>(`${path}/${encodeURIComponent(selectedVersion.value)}`, request.signal)
    const next = readKnowledgeVersion(value, props.groupId, selectedBranch.value)
    if (next.id !== selectedVersion.value) throw message('workflow.error_KNOWLEDGE_RESPONSE_INVALID')
    if (ticket === generation) detail.value = next
  } catch (reason) { if (ticket === generation && !request.signal.aborted) error.value = reason }
  finally { if (ticket === generation) loading.value = false }
}
function chooseBranch(value: string) { if (blocked.value) return; selectedBranch.value = value; selectedVersion.value = ''; offset.value = 0; if (props.baseline) emit('choose', value, ''); void refresh() }
function chooseVersion(value: string) { if (blocked.value) return; selectedVersion.value = value; if (!value && props.baseline) emit('choose', selectedBranch.value, ''); void refresh() }
async function createBranch() {
  if (blocked.value || creating.value || !name.value.trim()) return
  controller?.abort(); const ticket = ++generation; const request = new AbortController(); controller = request; creating.value = true; error.value = ''
  try {
    const value = await knowledgeRequest<{ branch: KnowledgeBranch; version: unknown }>(`${base.value}/branches`, request.signal, { name: name.value.trim() })
    readBranches({ items: [value.branch], total: 1 }, props.groupId); readKnowledgeVersion(value.version, props.groupId, value.branch.id)
    if (ticket === generation) { name.value = ''; selectedBranch.value = value.branch.id; selectedVersion.value = ''; offset.value = 0; if (props.baseline) emit('choose', selectedBranch.value, ''); void refresh() }
  } catch (reason) { if (ticket === generation && !request.signal.aborted) error.value = reason }
  finally { if (ticket === generation || request.signal.aborted) creating.value = false }
}
watch(() => [props.projectId, props.groupId, props.branchId, props.versionId], () => { selectedBranch.value = props.branchId; selectedVersion.value = props.versionId; offset.value = 0; branchOffset.value = 0; name.value = ''; expanded.value = false; filter.value = 'all'; void refresh() }, { immediate: true })
watch(() => props.suspended, () => { void refresh() })
onBeforeUnmount(() => { generation++; controller?.abort() })
</script>
<template><section class="project-knowledge-panel" :inert="suspended || undefined" data-knowledge-panel>
  <KnowledgePicker :label="t('workflow.knowledgeBranch')" :value="selectedBranch" :options="branchOptions" :disabled="blocked || loading || creating" :placeholder="t('workflow.knowledgeChooseBranch')" @choose="chooseBranch" />
  <KnowledgePicker :label="t('workflow.knowledgeVersion')" :value="selectedVersion" :options="versionOptions" :disabled="blocked || loading || creating || !selectedBranch" :placeholder="t('workflow.knowledgeChooseVersion')" @choose="chooseVersion" />
  <div class="knowledge-actions"><button type="button" class="text-button" :disabled="loading || creating" @click="expanded = !expanded">{{ t(expanded ? 'workflow.knowledgeHide' : 'workflow.knowledgeView') }}</button><button type="button" class="text-button" :disabled="loading || creating" @click="refresh">{{ t('media.refresh') }}</button><button v-if="baseline" type="button" class="secondary-button compact-button" :disabled="blocked || !detail || loading || creating" data-knowledge-baseline @click="emit('choose', selectedBranch, detail!.id)">{{ t('workflow.knowledgeUseBaseline') }}</button></div>
  <p v-if="loading" role="status">{{ t('workflow.loadingRun') }}</p><p v-if="error" role="alert">{{ displayError(error) }}</p>
  <div v-if="expanded" class="knowledge-detail">
    <nav v-if="branchTotal > 20" class="knowledge-actions"><span>{{ t('workflow.knowledgeBranch') }}</span><button type="button" class="text-button" :disabled="loading || branchOffset === 0" @click="branchOffset = Math.max(0, branchOffset - 20); refresh()">{{ t('batch.previous') }}</button><span>{{ branchOffset + 1 }}–{{ Math.min(branchOffset + 20, branchTotal) }} / {{ branchTotal }}</span><button type="button" class="text-button" :disabled="loading || branchOffset + 20 >= branchTotal" @click="branchOffset += 20; refresh()">{{ t('batch.next') }}</button></nav>
    <form class="knowledge-create" @submit.prevent="createBranch"><input v-model="name" :aria-label="t('workflow.knowledgeBranchName')" :placeholder="t('workflow.knowledgeBranchName')" maxlength="200" :disabled="blocked || creating" data-knowledge-branch-name /><button class="secondary-button compact-button" type="submit" :disabled="blocked || creating || !name.trim()" data-knowledge-create>{{ t('workflow.knowledgeCreate') }}</button></form>
    <nav v-if="selectedBranch && total > 20" class="knowledge-actions"><button type="button" class="text-button" :disabled="loading || offset === 0" @click="offset = Math.max(0, offset - 20); refresh()">{{ t('batch.previous') }}</button><span>{{ offset + 1 }}–{{ Math.min(offset + 20, total) }} / {{ total }}</span><button type="button" class="text-button" :disabled="loading || offset + 20 >= total" @click="offset += 20; refresh()">{{ t('batch.next') }}</button></nav>
    <template v-if="detail"><dl class="knowledge-meta"><dt>{{ t('workflow.knowledgeVersion') }}</dt><dd>{{ detail.id }}</dd><dt>{{ t('workflow.knowledgeParent') }}</dt><dd>{{ detail.parent_version_id || '—' }}</dd><dt>{{ t('workflow.knowledgeSource') }}</dt><dd>{{ detail.source_run_id || t('workflow.knowledgeGenesis') }}</dd></dl>
      <nav class="knowledge-filters"><button v-for="value in ['all', 'explicit', 'inferred', 'conflict', 'revised']" :key="value" type="button" class="text-button" :aria-pressed="filter === value" @click="filter = value">{{ t(`workflow.knowledgeFilter_${value}`) }}</button></nav>
      <p v-if="!items.length">{{ t('workflow.knowledgeEmpty') }}</p>
      <details v-for="item in items" :key="item.id" class="knowledge-item"><summary><strong>{{ item.key }}</strong><span>{{ t(`workflow.knowledgeFilter_${itemStatus(item, detail.items)}`) }}</span></summary><p>{{ item.value }}</p><small>{{ kind(item.kind) }}</small><ul><li v-for="(evidence, index) in item.evidence" :key="index"><span>{{ evidence.source_id }} / {{ evidence.segment_id }}</span><blockquote>{{ evidence.quote }}</blockquote></li></ul><p v-if="item.supersedes.length">{{ t('workflow.knowledgeSupersedes') }} · {{ item.supersedes.join(' / ') }}</p></details>
    </template>
  </div>
</section></template>
