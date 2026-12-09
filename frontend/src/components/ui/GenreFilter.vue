<script setup lang="ts">
import { computed } from 'vue'
import Select from 'primevue/select'
import type { GenreCount } from '@/api/types'

/**
 * The genre filter a game-listing page carries: a dropdown of the labels the
 * library actually has, and the picks shown as pills so what is filtering the
 * grid is never hidden inside a closed control.
 *
 * The dropdown only offers labels not already picked — a second copy of a pill
 * would filter nothing new — and the control resets after each pick so it can
 * keep reading "Add genre" rather than showing the last choice as if it were
 * the whole filter.
 */
const props = withDefaults(defineProps<{
  modelValue: string[]
  options: GenreCount[]
  label?: string
}>(), { label: 'Add genre' })

const emit = defineEmits<{ 'update:modelValue': [value: string[]] }>()

const remaining = computed(() => props.options
  .filter((option) => !props.modelValue.includes(option.name))
  .map((option) => ({ label: `${option.name} · ${option.count}`, value: option.name })))

function add(name: unknown): void {
  const value = String(name || '')
  if (!value || props.modelValue.includes(value)) return
  emit('update:modelValue', [...props.modelValue, value])
}

function remove(name: string): void {
  emit('update:modelValue', props.modelValue.filter((value) => value !== name))
}

function clear(): void {
  emit('update:modelValue', [])
}
</script>

<template>
  <div class="genre-filter">
    <div v-if="modelValue.length" class="pills" role="list" aria-label="Genres filtering this list">
      <span v-for="name in modelValue" :key="name" class="genre-pill" role="listitem">
        {{ name }}
        <button type="button" class="x" :title="`Stop filtering by ${name}`" :aria-label="`Stop filtering by ${name}`" @click="remove(name)">×</button>
      </span>
      <button v-if="modelValue.length > 1" class="btn small ghost" type="button" @click="clear">Clear</button>
    </div>
    <Select
      v-if="remaining.length"
      :model-value="''"
      :options="remaining"
      option-label="label"
      option-value="value"
      :placeholder="label"
      :aria-label="label"
      filter
      filter-placeholder="Search genres"
      style="min-width:190px"
      @update:model-value="add"
    />
    <span v-else-if="!modelValue.length" class="note">RomM has no genres for these games yet.</span>
  </div>
</template>
