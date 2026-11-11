<script setup lang="ts">
import KnowledgePicker from './KnowledgePicker.vue'
import ProjectKnowledgePanel from './ProjectKnowledgePanel.vue'
import { t } from '../i18n'
import type { AudioGroupSummary } from '../composables/useProjectMedia'
defineProps<{ projectId: string; groups: Record<string, AudioGroupSummary>; groupId: unknown; branchId: unknown; versionId: unknown; locked: boolean }>()
const emit = defineEmits<{ update: [groupId: string, branchId: string, versionId: string] }>()
function text(value: unknown) { return typeof value === 'string' ? value : '' }
</script>
<template><div class="node-knowledge-input" @pointerdown.stop @click.stop @dblclick.stop @keydown.stop @keyup.stop @wheel.stop><KnowledgePicker :label="t('media.group')" :value="text(groupId)" :options="Object.values(groups).map(group => ({ value: group.id, label: group.name }))" :disabled="locked" :placeholder="t('media.chooseGroup')" @choose="emit('update', $event, '', '')" /><ProjectKnowledgePanel :project-id="projectId" :group-id="text(groupId)" :branch-id="text(branchId)" :version-id="text(versionId)" :locked="locked" baseline @choose="(branch, version) => emit('update', text(groupId), branch, version)" /></div></template>
