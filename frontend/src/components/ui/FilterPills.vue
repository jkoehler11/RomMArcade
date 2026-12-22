<script setup lang="ts">
import type { FilterOption } from '@/lib/filters'
import { optionLabel } from '@/lib/filters'

/** The picks of one filter dropdown, each with its own way out. */
const props = defineProps<{
  modelValue: string[]
  options: FilterOption[]
  /** What the pills are, for a screen reader: "Platforms". */
  label: string
}>()

const emit = defineEmits<{ 'update:modelValue': [value: string[]] }>()

function remove(value: string): void {
  emit('update:modelValue', props.modelValue.filter((entry) => entry !== value))
}
</script>

<template>
  <div v-if="modelValue.length" class="pills" role="list" :aria-label="`${label} filtering this list`">
    <span v-for="value in modelValue" :key="value" class="filter-pill" role="listitem">
      {{ optionLabel(options, value) }}
      <button
        type="button"
        class="x"
        :title="`Stop filtering by ${optionLabel(options, value)}`"
        :aria-label="`Stop filtering by ${optionLabel(options, value)}`"
        @click="remove(value)"
      >×</button>
    </span>
  </div>
</template>
