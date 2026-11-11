<script setup lang="ts">
import { ref, watch } from 'vue'
const props = defineProps<{ label: string; value: string; options: { value: string; label: string }[]; disabled?: boolean; placeholder: string }>()
const emit = defineEmits<{ choose: [value: string] }>()
const menu = ref<HTMLDetailsElement | null>(null)
function choose(value: string) { if (props.disabled) return; emit('choose', value); if (menu.value) menu.value.open = false }
watch(() => props.disabled, () => { if (menu.value) menu.value.open = false })
</script>
<template><div class="knowledge-picker"><span class="node-config-label">{{ label }}</span><details ref="menu" @keydown.esc.stop="menu && (menu.open = false)"><summary :aria-disabled="disabled" :tabindex="disabled ? -1 : 0" @click="disabled && $event.preventDefault()">{{ options.find(option => option.value === value)?.label || value || placeholder }}</summary><div v-if="!disabled" class="knowledge-picker-options"><button type="button" :aria-pressed="!value" @click="choose('')">{{ placeholder }}</button><button v-for="option in options" :key="option.value" type="button" :aria-pressed="option.value === value" @click="choose(option.value)">{{ option.label }}</button></div></details></div></template>
