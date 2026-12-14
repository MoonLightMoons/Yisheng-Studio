<script setup lang="ts">
import { reactive } from 'vue'
import { hasMessage, t } from '../i18n'
import type { CourseFilters } from './useCoursePage'

defineProps<{ fields: {
  key: string
  label: string
  type?: 'date' | 'number'
  maxLength?: number
  min?: number
  max?: number
  options?: { value: string; label: string }[]
}[]; disabled?: boolean }>()
const emit = defineEmits<{ search: [filters: CourseFilters] }>()
const draft = reactive<Record<string, string | number | undefined>>({})
function search() {
  const filters: CourseFilters = {}
  for (const [key, value] of Object.entries(draft)) {
    if (value !== undefined) filters[key] = String(value)
  }
  emit('search', filters)
}

function clear() {
  for (const key of Object.keys(draft)) delete draft[key]
  emit('search', {})
}
</script>

<template>
  <form class="course-filters" @submit.prevent="search">
    <label v-for="field in fields" :key="field.key">
      {{ t(field.label) }}
      <select v-if="field.options" v-model="draft[field.key]" :disabled="disabled">
        <option :value="undefined">{{ t('course.all') }}</option>
        <option v-for="option in field.options" :key="option.value" :value="option.value">
          {{ hasMessage(option.label) ? t(option.label) : option.label }}
        </option>
      </select>
      <input v-else v-model="draft[field.key]" :type="field.type || 'search'" :min="field.min" :max="field.max"
        :maxlength="field.maxLength" :disabled="disabled" />
    </label>
    <div class="course-actions">
      <button class="secondary-button compact-button" type="submit" :disabled="disabled">{{ t('course.search') }}</button>
      <button class="text-button" type="button" :disabled="disabled" @click="clear">{{ t('course.clearFilters') }}</button>
    </div>
  </form>
</template>

<style>
.course-app .course-filters {
  display: flex;
  align-items: end;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 16px;
  padding: 12px;
  border: 1px solid #dde2d3;
  border-radius: 10px;
  background: #fafaf5;
}
.course-filters label { flex: 1 1 125px; min-width: 0; }
.course-filters .course-actions { min-height: 39px; }
.course-tabs { flex-wrap: wrap; }
.course-pager { align-items: center; flex-wrap: wrap; }
</style>
