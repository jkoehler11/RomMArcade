<script setup lang="ts">
import { computed, ref } from 'vue'
import { useQueryClient } from '@tanstack/vue-query'
import Select from 'primevue/select'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import { machineLabel } from '@/api/machine'
import { useDownloadsStore } from '@/composables/useDownloads'
import { useInstallsQuery, usePlatformsQuery } from '@/composables/queries'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { useGenreKeys, useSortKey, useViewMode } from '@/lib/storage'
import { plural, timeAgo } from '@/lib/format'
import { genreOptionsFrom, matchesGenres, pseudoRomFromInstall, platformForSlug, withInstallJob } from '@/lib/rom'
import { nameGrouping } from '@/lib/letters'
import { platformOf } from '@/lib/platformGroups'
import AppIcon from '@/components/ui/AppIcon.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import GameGrid from '@/components/rom/GameGrid.vue'
import GenreFilter from '@/components/ui/GenreFilter.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import PageSkeleton from '@/components/ui/PageSkeleton.vue'
import ViewToggle from '@/components/ui/ViewToggle.vue'

const status = useStatusStore()
const downloads = useDownloadsStore()
const toasts = useToasts()
const queryClient = useQueryClient()
const installsQuery = useInstallsQuery()
const platformsQuery = usePlatformsQuery()
const { mode, setMode } = useViewMode('installed')
const { sort, setSort } = useSortKey('installed')
const { genres, setGenres } = useGenreKeys('installed')
const checking = ref(false)

const sortOptions = [
  { label: 'Name A–Z', value: 'name' },
  { label: 'Newest installed', value: 'newest' },
  { label: 'Largest first', value: 'size' },
  { label: 'Platform A–Z', value: 'platform' },
]

const playable = computed(() => status.emulationReady.value)
const roms = computed(() => {
  const list = installsQuery.installs.value.map((entry) =>
    withInstallJob(
      pseudoRomFromInstall(entry, platformForSlug(platformsQuery.platforms.value, entry.platform)),
      downloads.jobs.value,
    ),
  )
  // The service hands installs back newest first; the A–Z view wants the name
  // order the grid sections by letter, and the platform view the order the
  // server would have produced, made here because this list is local.
  if (sort.value === 'platform') {
    return [...list].sort((a, b) => {
      const left = platformOf(a)
      const right = platformOf(b)
      if (Boolean(left) !== Boolean(right)) return left ? -1 : 1
      const byPlatform = left && right
        ? left.name.localeCompare(right.name, undefined, { sensitivity: 'base' })
        : 0
      return byPlatform || String(a.name).localeCompare(String(b.name), undefined, { sensitivity: 'base' })
    })
  }
  // The size each card shows; an install recorded without one goes last.
  if (sort.value === 'size') {
    return [...list].sort((a, b) =>
      (b.size || 0) - (a.size || 0)
        || String(a.name).localeCompare(String(b.name), undefined, { sensitivity: 'base' }))
  }
  if (sort.value !== 'name') return list
  return [...list].sort((a, b) => String(a.name).localeCompare(String(b.name), undefined, { sensitivity: 'base' }))
})
// Every install is already on the page, so its genres filter in place and the
// dropdown is built from what this machine actually holds.
const shown = computed(() => roms.value.filter((rom) => matchesGenres(rom, genres.value)))
const genreFacet = computed(() => genreOptionsFrom(roms.value))
const history = computed(() => installsQuery.history.value.slice(0, 12))

/** The platform's name as the rest of the page writes it, not its folder. */
function platformLabel(value: unknown): string {
  const slug = String(value || '')
  const platform = platformForSlug(platformsQuery.platforms.value, slug)
  return platform?.display_name || platform?.name || slug
}

async function checkFiles(): Promise<void> {
  checking.value = true
  try {
    const result = await api.repairInstalls()
    await queryClient.invalidateQueries({ queryKey: keys.installs })
    await queryClient.invalidateQueries({ queryKey: keys.platforms })
    await queryClient.invalidateQueries({ queryKey: keys.romsRoot })
    toasts.toast(
      result.removed ? `Removed ${result.removed} missing install${result.removed === 1 ? '' : 's'}` : 'Every install still exists on disk',
      'good',
    )
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    checking.value = false
  }
}
</script>

<template>
  <PageHeader
    :eyebrow="`On ${machineLabel}`"
    title="Installed"
    :sub="installsQuery.installs.value.length
      ? `${plural(installsQuery.installs.value.length, 'game')} ready to play${!playable ? ' (emulation off)' : ''}`
      : 'Nothing installed by RomMArcade yet'"
  >
    <template #actions>
      <ViewToggle v-if="roms.length" :model-value="mode" @update:model-value="setMode" />
      <Select
        v-if="roms.length"
        :model-value="sort"
        :options="sortOptions"
        option-label="label"
        option-value="value"
        aria-label="Sort installed games"
        style="width:180px"
        @update:model-value="setSort"
      />
      <button class="btn" type="button" :disabled="checking" @click="checkFiles">
        <span v-if="checking" class="spinner" />
        <AppIcon v-else name="refresh" />
        {{ checking ? 'Checking…' : 'Check files' }}
      </button>
    </template>
  </PageHeader>

  <PageSkeleton v-if="installsQuery.isPending.value" :cards="10" />
  <template v-else>
    <GenreFilter
      v-if="roms.length"
      :model-value="genres"
      :options="genreFacet"
      @update:model-value="setGenres"
    />
    <GameGrid
      v-if="shown.length"
      :roms="shown"
      :mode="mode"
      :show-play="playable"
      eager
      :grouping="sort === 'name' ? nameGrouping(shown.length) : sort === 'platform' ? 'platform' : 'none'"
    />
    <EmptyState
      v-else-if="roms.length"
      glyph="download"
      title="No install has those genres"
      :body="`Nothing on ${machineLabel} is labelled ${genres.join(', ')}. Remove a pill to see the rest.`"
    >
      <button class="btn" type="button" @click="setGenres([])">Clear the genre filter</button>
    </EmptyState>
    <EmptyState
      v-else
      glyph="download"
      title="No installs yet"
      body="Open any game and press Install. RomMArcade puts it in the right game folder and remembers it here."
    >
      <RouterLink class="btn primary" to="/library">Browse the library</RouterLink>
    </EmptyState>

    <template v-if="history.length">
      <h2 class="section-title">Recently played</h2>
      <div class="file-list">
        <RouterLink
          v-for="entry in history"
          :key="`${entry.rom_id}-${entry.played_at}`"
          class="file-row"
          :to="`/game/${entry.rom_id}`"
        >
          <AppIcon name="clock" />
          <span class="n">{{ entry.name }}</span>
          <span>{{ platformLabel(entry.platform) }}</span>
          <span>{{ timeAgo(entry.played_at) }}</span>
        </RouterLink>
      </div>
    </template>
  </template>
</template>