<script setup lang="ts">
import { t } from '../i18n'
defineProps<{ total: number; limit: number; offset: number; busy?: boolean }>()
defineEmits<{ page: [offset: number] }>()
</script>
<template><nav v-if="total > limit" class="course-pager" :aria-label="t('course.pagination')"><button type="button" class="secondary-button compact-button" :disabled="busy || offset === 0" @click="$emit('page', Math.max(0, offset-limit))">{{ t('course.previous') }}</button><span>{{ offset+1 }}–{{ Math.min(total,offset+limit) }} / {{ total }}</span><button type="button" class="secondary-button compact-button" :disabled="busy || offset+limit >= total" @click="$emit('page',offset+limit)">{{ t('course.next') }}</button></nav></template>
