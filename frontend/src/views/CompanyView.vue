<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { usePlatformsQuery } from '@/composables/queries'
import { companyName } from '@/lib/platforms'
import AppIcon from '@/components/ui/AppIcon.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import PageSkeleton from '@/components/ui/PageSkeleton.vue'
import PlatformCard from '@/components/ui/PlatformCard.vue'

/**
 * One company's systems, the middle crumb between the shelf and a platform.
 * The page is a plain grid: it is where "Nintendo → SNES → Super Mario World"
 * starts, so it answers "what else did they make" without a filter to undo.
 */
const route = useRoute()
const platformsQuery = usePlatformsQuery()
const name = computed(() => String(route.params.name || ''))

const systems = computed(() =>
  platformsQuery.platforms.value.filter(
    (platform) => platform.is_game_platform !== false
      && companyName(platform).toLowerCase() === name.value.toLowerCase(),
  ),
)
const games = computed(() =>
  systems.value.reduce((total, platform) => total + (Number(platform.game_count ?? platform.rom_count) || 0), 0),
)
</script>

<template>
  <PageSkeleton v-if="platformsQuery.isPending.value" :cards="8" />

  <template v-else>
    <nav class="breadcrumbs" aria-label="Breadcrumb">
      <RouterLink to="/">Library</RouterLink>
      <span class="sep" aria-hidden="true">/</span>
      <RouterLink to="/platforms">Platforms</RouterLink>
      <span class="sep" aria-hidden="true">/</span>
      <span aria-current="page">{{ name }}</span>
    </nav>

    <PageHeader
      eyebrow="Company"
      :title="name"
      :sub="systems.length
        ? `${systems.length} system${systems.length === 1 ? '' : 's'} · ${games} game${games === 1 ? '' : 's'} in this library`
        : 'No systems from this company are in the library'"
    >
      <template #actions>
        <RouterLink class="btn ghost" to="/platforms"><AppIcon name="grid" /> All platforms</RouterLink>
      </template>
    </PageHeader>

    <div v-if="systems.length" class="rail-track">
      <PlatformCard v-for="platform in systems" :key="platform.id" :platform="platform" />
    </div>

    <EmptyState
      v-else
      glyph="grid"
      title="No systems here"
      :body="`RomM has no platform from ${name} in this library.`"
    >
      <RouterLink class="btn" to="/platforms">All platforms</RouterLink>
    </EmptyState>
  </template>
</template>
