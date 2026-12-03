<script setup lang="ts">
import { computed, ref } from 'vue'
import { useQueryClient } from '@tanstack/vue-query'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import { useDownloadsStore } from '@/composables/useDownloads'
import { useInstallsQuery, usePlatformsQuery } from '@/composables/queries'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { useViewMode } from '@/lib/storage'
import { plural, timeAgo } from '@/lib/format'
import { pseudoRomFromInstall, platformForSlug, withInstallJob } from '@/lib/rom'
import AppIcon from '@/components/ui/AppIcon.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import GameGrid from '@/components/rom/GameGrid.vue'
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
const checking = ref(false)

const playable = computed(() => status.emulationReady.value)
const roms = computed(() =>
  installsQuery.installs.value.map((entry) =>
    withInstallJob(
      pseudoRomFromInstall(entry, platformForSlug(platformsQuery.platforms.value, entry.platform)),
      downloads.jobs.value,
    ),
  ),
)
const history = computed(() => installsQuery.history.value.slice(0, 12))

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
    eyebrow="On this machine"
    title="Installed"
    :sub="installsQuery.installs.value.length
      ? `${plural(installsQuery.installs.value.length, 'game')} ready to play${!playable ? ' (emulation off)' : ''}`
      : 'Nothing installed by RomMArcade yet'"
  >
    <template #actions>
      <ViewToggle v-if="roms.length" :model-value="mode" @update:model-value="setMode" />
      <button class="btn" type="button" :disabled="checking" @click="checkFiles">
        <span v-if="checking" class="spinner" />
        <AppIcon v-else name="refresh" />
        {{ checking ? 'Checking…' : 'Check files' }}
      </button>
    </template>
  </PageHeader>

  <PageSkeleton v-if="installsQuery.isPending.value" :cards="10" />
  <template v-else>
    <GameGrid v-if="roms.length" :roms="roms" :mode="mode" :show-play="playable" eager />
    <EmptyState
      v-else
      glyph="download"
      title="No installs yet"
      body="Open any game and press Install. RomMArcade puts it in the right game folder and remembers it here."
    >
      <RouterLink class="btn primary" to="/">Browse the library</RouterLink>
    </EmptyState>

    <template v-if="history.length">
      <h2 class="section-title">Recently played</h2>
      <div class="file-list">
        <div v-for="entry in history" :key="`${entry.rom_id}-${entry.played_at}`" class="file-row">
          <AppIcon name="clock" />
          <span class="n">{{ entry.name }}</span>
          <span>{{ entry.platform || '' }}</span>
          <span>{{ timeAgo(entry.played_at) }}</span>
        </div>
      </div>
    </template>
  </template>
</template>
