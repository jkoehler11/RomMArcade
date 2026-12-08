<script setup lang="ts">
import { computed, ref } from 'vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { RomDetail } from '@/api/types'
import { shortDate } from '@/lib/format'
import AppIcon from '../ui/AppIcon.vue'
import EmptyState from '../ui/EmptyState.vue'

const props = defineProps<{ rom: RomDetail }>()
const queryClient = useQueryClient()
const refreshing = ref(false)

const scoresQuery = useQuery({
  queryKey: computed(() => keys.romHighscores(props.rom.id)),
  queryFn: () => api.romHighscores(props.rom.id),
  staleTime: 30_000,
})

const data = computed(() => scoresQuery.data.value)
const tables = computed(() => data.value?.tables || [])
const fields = computed(() => data.value?.fields || [])
const state = computed(() => data.value?.state || '')
const source = computed(() => data.value?.source || {})

/**
 * Table titles are optional in a description: a game with one board has none,
 * a game with a main and a beginner table names both.
 */
function titleFor(id: string, index: number): string {
  return id || (tables.value.length > 1 ? `Table ${index + 1}` : 'High scores')
}

/**
 * A column of numbers is right-aligned, so its header has to be too — otherwise
 * RANK sits over the left edge of a right-aligned column.  The first rows say
 * what the column holds; a level name like "1" is still text, so only a column
 * whose every sampled cell is a plain number is treated as numbers.
 */
function numericColumn(table: { rows: string[][] }, position: number): boolean {
  const sample = table.rows.slice(0, 10).map((row) => (row[position] || '').trim()).filter(Boolean)
  return sample.length > 0 && sample.every((cell) => /^[-+]?\d+$/.test(cell))
}

function sourceLine(): string {
  const parts: string[] = []
  if (source.value.folder) parts.push(`${source.value.folder}/${source.value.name || ''}`)
  else if (source.value.name) parts.push(source.value.name)
  if (source.value.modified) parts.push(`last written ${shortDate(source.value.modified)}`)
  return parts.join(' · ')
}

async function refresh(): Promise<void> {
  refreshing.value = true
  try {
    const fresh = await api.romHighscores(props.rom.id, true)
    queryClient.setQueryData(keys.romHighscores(props.rom.id), fresh)
  } finally {
    refreshing.value = false
  }
}
</script>

<template>
  <div class="highscores-pane">
    <p v-if="scoresQuery.isPending.value" class="note">Reading the scores MAME saved…</p>

    <EmptyState
      v-else-if="state === 'no-file'"
      glyph="trophy"
      title="No high score saved yet"
      :body="data?.reason || 'MAME writes this game\'s table when a game ends.'"
    />

    <EmptyState
      v-else-if="state === 'no-decoder'"
      glyph="info"
      title="hi2txt is not installed"
      :body="data?.reason || 'RomMArcade reads scores with hi2txt; point it at the tool in Settings.'"
    >
      <RouterLink class="btn small" to="/settings/highscores">Open Settings</RouterLink>
    </EmptyState>

    <EmptyState
      v-else-if="state === 'unreadable'"
      glyph="alert"
      title="hi2txt could not read this file"
      :body="data?.reason || 'The saved file does not match any description hi2txt has for this machine.'"
    >
      <button class="btn small" type="button" :disabled="refreshing" @click="refresh">
        <span v-if="refreshing" class="spinner" />
        <AppIcon v-else name="refresh" :size="14" />
        Read it again
      </button>
    </EmptyState>

    <EmptyState
      v-else-if="!tables.length"
      glyph="trophy"
      title="No score table came back"
      :body="data?.reason || 'hi2txt read the file but found nothing to show.'"
    />

    <template v-else>
      <div class="highscores-head">
        <div class="grow">
          <div class="saves-title">
            High scores
            <span class="chip">{{ data?.game }}</span>
            <span v-if="data?.decoder.label" class="chip ok">{{ data?.decoder.label }}</span>
          </div>
          <p class="note">
            Read from <span class="mono">{{ sourceLine() }}</span>. The table belongs to MAME,
            not to RomM: it changes when the game saves a score on this machine.
          </p>
        </div>
        <button class="btn small" type="button" :disabled="refreshing" @click="refresh">
          <span v-if="refreshing" class="spinner" />
          <AppIcon v-else name="refresh" :size="14" />
          Read again
        </button>
      </div>

      <div v-if="fields.length" class="highscore-fields">
        <div v-for="field in fields" :key="field.id" class="highscore-field">
          <div class="k">{{ field.id }}</div>
          <div class="v">{{ field.value }}</div>
        </div>
      </div>

      <section v-for="(table, index) in tables" :key="`${table.id}-${index}`" class="highscore-table">
        <h3>{{ titleFor(table.id, index) }}</h3>
        <div class="highscore-scroll">
          <table>
            <thead>
              <tr>
                <th
                  v-for="(column, position) in table.columns"
                  :key="`${column}-${position}`"
                  :class="{ num: numericColumn(table, position) }"
                >
                  {{ column }}
                </th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="(row, line) in table.rows" :key="line" :class="{ top: line === 0 }">
                <td
                  v-for="(cell, position) in row"
                  :key="position"
                  :class="{ num: /^[-+]?\d+$/.test(cell), mono: true }"
                >
                  {{ cell }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </template>
  </div>
</template>
