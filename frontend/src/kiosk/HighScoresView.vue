<script setup lang="ts">
/** A game's high score tables, as MAME saved them on this machine. */
import { computed, onMounted, ref } from 'vue'
import type { HighScoresResponse } from '@/api/types'
import { numericColumn, tableTitle } from '@/lib/highscores'

const props = defineProps<{ name: string; scores: HighScoresResponse; tabKeys: [string, string] }>()
const emit = defineEmits<{ close: [] }>()

const at = ref(0)
const tables = computed(() => props.scores.tables)
const table = computed(() => tables.value[at.value])
const root = ref<HTMLElement | null>(null)
const body = ref<HTMLElement | null>(null)
onMounted(() => root.value?.querySelector<HTMLElement>('.bp-pad-head > .btn')?.focus({ preventScroll: true }))

function show(index: number): void {
  at.value = index
  if (body.value) body.value.scrollTop = 0
}
/** The shoulders, and left and right, go through the tables. */
function turn(step: 1 | -1 = 1): void {
  const count = tables.value.length
  if (count > 1) show((at.value + step + count) % count)
}
function move(direction: 'up' | 'down' | 'left' | 'right'): void {
  if (direction === 'left' || direction === 'right') turn(direction === 'left' ? -1 : 1)
  else if (body.value) body.value.scrollTop += (direction === 'up' ? -1 : 1) * Math.max(80, body.value.clientHeight / 3)
}
defineExpose({ turn, move })
</script>

<template>
  <section ref="root" class="bp-scores" role="dialog" aria-modal="true" :aria-label="`High scores for ${name}`">
    <header class="bp-pad-head">
      <h2>{{ name }}</h2>
      <button type="button" class="btn small ghost" @click="emit('close')">Close</button>
    </header>
    <div v-if="tables.length > 1" class="bp-tabs" role="tablist" aria-label="High score tables">
      <kbd v-if="tabKeys[0]" class="keycap" aria-hidden="true">{{ tabKeys[0] }}</kbd>
      <button v-for="(one, index) in tables" :key="index" type="button" class="bp-tab" role="tab" :aria-selected="index === at" @click="show(index)">{{ tableTitle(tables, index) }}</button>
      <kbd v-if="tabKeys[1]" class="keycap" aria-hidden="true">{{ tabKeys[1] }}</kbd>
    </div>
    <p v-else class="bp-scores-title">{{ tableTitle(tables, 0) }}</p>
    <div ref="body" class="bp-scores-body">
      <table v-if="table" :class="{ wide: table.columns.length > 5 }">
        <thead>
          <tr><th v-for="(column, position) in table.columns" :key="position" scope="col" :class="{ num: numericColumn(table, position) }">{{ column }}</th></tr>
        </thead>
        <tbody>
          <tr v-for="(row, line) in table.rows" :key="line">
            <td v-for="(cell, position) in row" :key="position" :class="{ num: numericColumn(table, position) }">{{ cell }}</td>
          </tr>
        </tbody>
      </table>
      <dl v-if="scores.fields.length" class="bp-facts">
        <div v-for="field in scores.fields" :key="field.id"><dt>{{ field.id }}</dt><dd>{{ field.value }}</dd></div>
      </dl>
    </div>
  </section>
</template>
