<script setup lang="ts">
import { computed } from 'vue'
import type { RomDetail } from '@/api/types'

const props = defineProps<{ rom: RomDetail }>()

function playerLabel(value: unknown): string {
  const text = String(value || '').trim()
  if (!text) return ''
  const numbers = text.match(/\d+/g) || []
  const most = numbers.length ? Math.max(...numbers.map(Number)) : null
  if (most === 1) return 'Single player'
  if (most && most > 1) return `${text} players`
  return text
}

const rows = computed(() => {
  const out: Array<[string, string | string[]]> = []
  if (props.rom.players) out.push(['Players', playerLabel(props.rom.players)])
  const ratings = (props.rom.age_ratings || []).map((row) => row.label).filter(Boolean) as string[]
  if (ratings.length) out.push(['Age rating', ratings])
  return out
})

const sections = computed(() => {
  const all: Array<[string, string[]]> = [
    ['Genres', props.rom.genres || []],
    ['Developers', props.rom.developers || []],
    ['Publishers', props.rom.publishers || []],
    ['Companies', props.rom.companies || []],
    ['Franchises', props.rom.franchises || []],
    ['Collections', props.rom.meta_collections || []],
  ]
  // RomM shows the merged Companies list only when the split lists are empty.
  const present = all.filter(([, values]) => values.length)
  if ((props.rom.developers || []).length || (props.rom.publishers || []).length) {
    return present.filter(([label]) => label !== 'Companies')
  }
  return present
})

const hasContent = computed(() => rows.value.length || sections.value.length)
</script>

<template>
  <section v-if="hasContent" class="game-info">
    <div v-if="rows.length" class="info-rows">
      <div v-for="[label, value] in rows" :key="label" class="info-row">
        <span class="k">{{ label }}</span>
        <span v-if="Array.isArray(value)" class="chips">
          <span v-for="item in value" :key="item" class="info-chip">{{ item }}</span>
        </span>
        <span v-else class="v">{{ value }}</span>
      </div>
    </div>
    <div v-if="sections.length" class="info-grid">
      <div v-for="[label, values] in sections" :key="label" class="info-section">
        <div class="k">{{ label }}</div>
        <span class="chips">
          <span v-for="value in values" :key="value" class="info-chip">{{ value }}</span>
        </span>
      </div>
    </div>
  </section>
</template>
