<script setup lang="ts">
import { computed } from 'vue'
import type { RomDetail } from '@/api/types'
import type { IconName } from '../ui/icons'
import { useMetadataLinks, type MetadataKind } from '@/composables/useMetadataLinks'
import AppIcon from '../ui/AppIcon.vue'
import AgeRatingBadge from '../ui/AgeRatingBadge.vue'

const props = defineProps<{ rom: RomDetail }>()
const { linkFor } = useMetadataLinks(() => props.rom)

function playerLabel(value: unknown): string {
  const text = String(value || '').trim()
  if (!text) return ''
  const numbers = text.match(/\d+/g) || []
  const most = numbers.length ? Math.max(...numbers.map(Number)) : null
  if (most === 1) return 'Single player'
  if (most && most > 1) return `${text} players`
  return text
}

const players = computed(() => playerLabel(props.rom.players))
const ratings = computed(() => (props.rom.age_ratings || []).filter((row) => row.label))

const sections = computed(() => {
  const all: Array<{ label: string; icon: IconName; kind: MetadataKind; names: string[] }> = [
    { label: 'Genres', icon: 'tag', kind: 'genre', names: props.rom.genres || [] },
    { label: 'Developers', icon: 'code', kind: 'developer', names: props.rom.developers || [] },
    { label: 'Publishers', icon: 'building', kind: 'publisher', names: props.rom.publishers || [] },
    { label: 'Companies', icon: 'building', kind: 'company', names: props.rom.companies || [] },
    { label: 'Franchises', icon: 'layers', kind: 'franchise', names: props.rom.franchises || [] },
    { label: 'Collections', icon: 'grid', kind: 'collection', names: props.rom.meta_collections || [] },
  ]
  // RomM shows the merged Companies list only when the split lists are empty.
  const present = all.filter((section) => section.names.length)
  if ((props.rom.developers || []).length || (props.rom.publishers || []).length) {
    return present.filter((section) => section.kind !== 'company')
  }
  return present
})

const hasContent = computed(() => players.value || ratings.value.length || sections.value.length)
</script>

<template>
  <section v-if="hasContent" class="game-info" aria-label="Game metadata">
    <div class="info-cards">
      <div v-if="players" class="info-card">
        <span class="k"><AppIcon name="people" :size="14" /> Players</span>
        <span class="v">{{ players }}</span>
      </div>
      <div v-if="ratings.length" class="info-card">
        <span class="k"><AppIcon name="shield" :size="14" /> Age rating</span>
        <span class="chips">
          <AgeRatingBadge v-for="(rating, index) in ratings" :key="`${index}:${rating.label}`" :rating="rating" />
        </span>
      </div>
      <div v-for="{ label, icon, kind, names } in sections" :key="label" class="info-card">
        <span class="k"><AppIcon :name="icon" :size="14" /> {{ label }}</span>
        <span class="chips">
          <template v-for="name in names" :key="name">
            <RouterLink v-if="linkFor(kind, name)" class="info-chip link" :to="linkFor(kind, name)!" :title="`More ${name} games`">{{ name }}</RouterLink>
            <span v-else class="info-chip">{{ name }}</span>
          </template>
        </span>
      </div>
    </div>
  </section>
</template>
