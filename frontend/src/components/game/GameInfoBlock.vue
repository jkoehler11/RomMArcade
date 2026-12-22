<script setup lang="ts">
import { computed } from 'vue'
import type { RomDetail } from '@/api/types'
import AgeRatingBadge from '../ui/AgeRatingBadge.vue'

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
  const out: Array<[string, string]> = []
  if (props.rom.players) out.push(['Players', playerLabel(props.rom.players)])
  return out
})
const ratings = computed(() => (props.rom.age_ratings || []).filter((row) => row.label))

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

const hasContent = computed(() => rows.value.length || ratings.value.length || sections.value.length)
</script>

<template>
  <section v-if="hasContent" class="game-info" aria-label="Game metadata">
    <div class="info-cards">
      <div v-for="[label, value] in rows" :key="label" class="info-card">
        <span class="k">{{ label }}</span>
        <span class="v">{{ value }}</span>
      </div>
      <div v-if="ratings.length" class="info-card">
        <span class="k">Age rating</span>
        <span class="chips">
          <AgeRatingBadge v-for="(rating, index) in ratings" :key="`${index}:${rating.label}`" :rating="rating" />
        </span>
      </div>
      <div v-for="[label, values] in sections" :key="label" class="info-card">
        <span class="k">{{ label }}</span>
        <span class="chips">
          <span v-for="value in values" :key="value" class="info-chip">{{ value }}</span>
        </span>
      </div>
    </div>
  </section>
</template>
