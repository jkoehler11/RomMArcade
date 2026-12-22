<script setup lang="ts">
import { computed } from 'vue'
import type { GenreCount } from '@/api/types'
import { genreFilterOptions } from '@/lib/filters'
import FilterPills from '@/components/ui/FilterPills.vue'
import FilterSelect from '@/components/ui/FilterSelect.vue'

/**
 * The genre filter a game-listing page carries: a dropdown of the labels the
 * library actually has, and the picks shown as pills so what is filtering the
 * grid is never hidden inside a closed control.
 *
 * The dropdown leads, so it does not move under its own open list as pills
 * are added.
 */
const props = defineProps<{
  modelValue: string[]
  options: GenreCount[]
}>()

const emit = defineEmits<{ 'update:modelValue': [value: string[]] }>()

const choices = computed(() => genreFilterOptions(props.options))
</script>

<template>
  <div class="genre-filter">
    <span v-if="!options.length && !modelValue.length" class="note">RomM has no genres for these games yet.</span>
    <template v-else>
      <FilterSelect :model-value="modelValue" :options="choices" label="Genres" @update:model-value="emit('update:modelValue', $event)" />
      <FilterPills :model-value="modelValue" :options="choices" label="Genres" @update:model-value="emit('update:modelValue', $event)" />
      <button v-if="modelValue.length > 1" class="btn small ghost" type="button" @click="emit('update:modelValue', [])">Clear</button>
    </template>
  </div>
</template>
