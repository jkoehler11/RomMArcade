<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import Select from 'primevue/select'
import type { RomDetail } from '@/api/types'
import AppIcon from '../ui/AppIcon.vue'

/**
 * The top of the game page: where this game sits in the library, what it is
 * called, and the one choice that changes which file the rest of the page is
 * about (its version).
 *
 * Actions and facts are not here.  They live in the rail beside the tabs, so
 * the hero stays a heading and a cover instead of a strip of six buttons that
 * pushes the tab strip below the fold.
 */
const props = defineProps<{
  rom: RomDetail
  platformSlug: string
}>()

const route = useRoute()
const router = useRouter()

const company = computed(() => String(props.rom.platform_company || ''))
const companyHref = computed(() => `/company/${encodeURIComponent(company.value)}`)
const versions = computed(() => props.rom.versions || [])
/**
 * RomM 5.5 classifies a ROM by its release type.  A hack, a translation or a
 * prototype is worth saying out loud at the top of the page; a plain game file
 * is not, so only the unusual ones get a chip.  Size, year, version and where
 * the file lives are facts about the file and belong in the rail.
 */
const RELEASE_LABELS: Record<string, string> = {
  hack: 'Hack',
  translation: 'Translation',
  prototype: 'Prototype',
  demo: 'Demo',
  mod: 'Mod',
  update: 'Update',
  dlc: 'DLC',
  patch: 'Patch',
}
const releaseLabel = computed(() => RELEASE_LABELS[String(props.rom.release_type || '').toLowerCase()] || '')
const genreText = computed(() => (props.rom.genres || []).filter(Boolean).join(' · '))
const activeTab = computed(() => String(route.params.tab || 'overview'))

function changeVersion(value: number): void {
  void router.push(`/game/${value}/${activeTab.value}`)
}
</script>

<template>
  <nav class="breadcrumbs" aria-label="Breadcrumb">
    <RouterLink to="/platforms">Platforms</RouterLink>
    <span class="sep" aria-hidden="true">/</span>
    <template v-if="company">
      <RouterLink :to="companyHref">{{ company }}</RouterLink>
      <span class="sep" aria-hidden="true">/</span>
    </template>
    <RouterLink v-if="platformSlug" :to="`/platform/${encodeURIComponent(platformSlug)}`">
      {{ rom.platform_name || platformSlug }}
    </RouterLink>
    <span v-else>{{ rom.platform_name || 'Platform' }}</span>
    <span class="sep" aria-hidden="true">/</span>
    <span aria-current="page">{{ rom.name }}</span>
  </nav>

  <div class="game-hero">
    <div v-if="rom.cover" class="hero-aura" aria-hidden="true">
      <img :src="`/api/cover/${rom.id}?size=large`" alt="" loading="eager">
    </div>
    <div class="art">
      <img v-if="rom.cover" :src="`/api/cover/${rom.id}?size=large`" alt="" loading="eager">
      <div v-else class="cover-fallback"><div class="mono-plate">{{ (rom.platform_fs_slug || rom.platform_name || 'ROM').toUpperCase() }}</div><div class="name">{{ rom.name }}</div></div>
    </div>
    <div>
      <p class="eyebrow">{{ rom.platform_name || 'Game' }}<template v-if="genreText"> · {{ genreText }}</template></p>
      <h1 class="game-title">{{ rom.name }}</h1>
      <p v-if="rom.summary" class="game-hero-summary">{{ rom.summary }}</p>

      <div v-if="versions.length > 1" class="version-pick">
        <span>Version</span>
        <Select
          :model-value="rom.id"
          :options="versions"
          option-label="file_name"
          option-value="id"
          style="min-width:240px"
          @update:model-value="changeVersion"
        />
      </div>

      <div v-if="versions.length > 1 || rom.has_multiple_files || releaseLabel" class="game-meta">
        <span v-if="versions.length > 1" class="chip">{{ versions.length }} versions</span>
        <span v-if="rom.has_multiple_files" class="chip">Multi-file</span>
        <span v-if="releaseLabel" class="chip warn">{{ releaseLabel }}</span>
      </div>
    </div>
  </div>
</template>
