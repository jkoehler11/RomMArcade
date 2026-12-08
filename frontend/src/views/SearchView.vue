<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { useDownloadsStore } from '@/composables/useDownloads'
import { useRomListQuery } from '@/composables/queries'
import { useStatusStore } from '@/composables/useStatus'
import { useViewMode } from '@/lib/storage'
import { withInstallJob } from '@/lib/rom'
import EmptyState from '@/components/ui/EmptyState.vue'
import GameGrid from '@/components/rom/GameGrid.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import PageSkeleton from '@/components/ui/PageSkeleton.vue'
import ViewToggle from '@/components/ui/ViewToggle.vue'

const route = useRoute()
const status = useStatusStore()
const downloads = useDownloadsStore()
const query = computed(() => String(route.params.query || '').trim())
const { mode, setMode } = useViewMode('search')
const list = useRomListQuery(() => ({ search: query.value, limit: 150, sort: 'name' }), Boolean(query.value))

const roms = computed(() => list.roms.value.map((rom) => withInstallJob(rom, downloads.jobs.value)))
const playable = computed(() => status.emulationReady.value)
</script>

<template>
  <PageHeader eyebrow="Search" :title="`“${query}”`" :sub="`${list.total.value} match${list.total.value === 1 ? '' : 'es'} in this RomM library`">
    <template #actions>
      <ViewToggle :model-value="mode" @update:model-value="setMode" />
    </template>
  </PageHeader>

  <PageSkeleton v-if="list.isPending.value" :cards="8" />
  <GameGrid v-else-if="roms.length" :roms="roms" :mode="mode" :show-play="playable" grouped />
  <EmptyState
    v-else
    glyph="search"
    title="Nothing matched"
    body="Try a shorter title, or search for the platform name."
  />
</template>
