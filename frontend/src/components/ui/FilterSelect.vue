<script setup lang="ts">
import MultiSelect from 'primevue/multiselect'
import type { FilterOption } from '@/lib/filters'

/**
 * A filter dropdown that takes several picks and stays open while they are
 * made.  The closed control reads its own name and how many are picked; what
 * they are is said by the pills (`FilterPills`) beside it.
 */
defineProps<{
  modelValue: string[]
  options: FilterOption[]
  label: string
}>()

const emit = defineEmits<{ 'update:modelValue': [value: string[]] }>()

function change(next: unknown): void {
  emit('update:modelValue', Array.isArray(next) ? next.map(String) : [])
}
</script>

<template>
  <MultiSelect
    class="filter-select"
    :model-value="modelValue"
    :options="options"
    option-label="label"
    option-value="value"
    :placeholder="label"
    :aria-label="modelValue.length ? `${label}, ${modelValue.length} selected` : label"
    :show-toggle-all="false"
    filter
    :filter-placeholder="`Search ${label.toLowerCase()}`"
    :empty-message="`No ${label.toLowerCase()} to pick`"
    :empty-filter-message="`No ${label.toLowerCase()} with that name`"
    @update:model-value="change"
  >
    <template #value>
      {{ label }}<span v-if="modelValue.length" class="filter-count">{{ modelValue.length }}</span>
    </template>
    <template #option="{ option }">
      <span class="filter-option">{{ option.label }}</span>
      <span v-if="option.count !== undefined" class="filter-option-count">{{ option.count }}</span>
    </template>
  </MultiSelect>
</template>
