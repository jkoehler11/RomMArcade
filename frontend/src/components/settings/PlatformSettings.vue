<script setup lang="ts">
import { computed } from 'vue'
import ToggleSwitch from 'primevue/toggleswitch'
import { useQueryClient } from '@tanstack/vue-query'
import { api, ApiError } from '@/api/client'
import { keys } from '@/api/keys'
import { usePlatformsQuery } from '@/composables/queries'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import PlatformNameIcon from '../ui/PlatformNameIcon.vue'
import EmptyState from '../ui/EmptyState.vue'

const status = useStatusStore()
const toasts = useToasts()
const queryClient = useQueryClient()
const platformsQuery = usePlatformsQuery(true)

const config = computed(() => status.config.value)
const hidden = computed(() => new Set(config.value?.platforms?.hidden || []))
const platforms = computed(() => platformsQuery.platforms.value.filter((platform) => platform.is_game_platform !== false))
const heavy = computed(() => platformsQuery.platforms.value.filter((platform) => (platform as unknown as { too_heavy?: boolean }).too_heavy
  && !hidden.value.has(platform.fs_slug || platform.slug)))
/** A cabinet refuses this list until the PIN; any other failure is not that. */
const locked = computed(() => platformsQuery.error.value instanceof ApiError && platformsQuery.error.value.kiosk)
const hardware = computed(() => status.status.value?.hardware || {})

async function saveHidden(slugs: string[]): Promise<void> {
  try {
    await api.saveConfig({ platforms: { hidden: slugs } })
    await status.refreshConfig()
    await queryClient.invalidateQueries({ queryKey: keys.platforms })
    await queryClient.invalidateQueries({ queryKey: keys.platformsAll })
    toasts.toast(slugs.length ? `${slugs.length} platform${slugs.length === 1 ? '' : 's'} hidden` : 'Every platform is shown', 'good')
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  }
}

async function toggle(platform: { fs_slug?: string; slug: string }, value: boolean): Promise<void> {
  const key = platform.fs_slug || platform.slug
  const next = new Set(hidden.value)
  if (value) next.delete(key)
  else next.add(key)
  await saveHidden([...next])
}

async function hideHeavy(): Promise<void> {
  const next = new Set(hidden.value)
  for (const platform of heavy.value) next.add(platform.fs_slug || platform.slug)
  await saveHidden([...next])
}
</script>

<template>
  <div class="platform-settings">
    <div class="card">
      <div class="card-head">
        <div class="grow">
          <h3>Platforms on this device</h3>
          <p class="sub">
            <template v-if="platformsQuery.isPending.value">Reading platforms from RomM…</template>
            <template v-else>{{ hidden.size }} hidden · {{ platforms.length - hidden.size }} shown on {{ hardware.label || hardware.tier || 'this device' }}.</template>
          </p>
        </div>
        <button v-if="heavy.length" class="btn small" type="button" @click="hideHeavy">
          Hide {{ heavy.length }} that look too heavy
        </button>
      </div>
      <p class="hint">
        Hiding a platform removes it from every shelf here, including search and Continue playing.
        Nothing is deleted, and the games are still in RomM.
      </p>
      <div v-if="platformsQuery.isPending.value" class="plat-list" style="margin-top:14px" aria-busy="true">
        <div v-for="n in 6" :key="n" class="skel row" />
        <span class="visually-hidden">Loading platforms from RomM</span>
      </div>
      <p v-else-if="platformsQuery.isError.value" class="note">
        <template v-if="locked">Kiosk mode is on. Enter the PIN on the Kiosk tab to change what this screen shows.</template>
        <template v-else>The list of platforms didn't load. Check the RomM address on the Server tab, then open this tab again.</template>
      </p>
      <div v-else class="plat-list" style="margin-top:14px">
        <div v-for="platform in platforms" :key="platform.id" class="plat-row" :class="{ 'hidden-now': hidden.has(platform.fs_slug || platform.slug) }">
          <div class="grow">
            <div class="nm name-line"><PlatformNameIcon :platform="platform" :size="20" /><span>{{ platform.display_name || platform.name || platform.fs_slug }}</span></div>
            <div class="sub">
              {{ Number(platform.game_count ?? platform.rom_count) || 0 }} games
              <template v-if="platform.local?.installed_count"> · {{ platform.local.installed_count }} installed</template>
              <template v-if="(platform as unknown as { too_heavy?: boolean }).too_heavy"> · likely too heavy for this device</template>
            </div>
          </div>
          <label class="plat-toggle">
            <ToggleSwitch :model-value="!hidden.has(platform.fs_slug || platform.slug)" @update:model-value="(value) => toggle(platform, Boolean(value))" />
            Show
          </label>
        </div>
      </div>
      <EmptyState
        v-if="platformsQuery.isSuccess.value && !platforms.length"
        glyph="grid"
        title="No platforms yet"
        body="RomM has not reported a platform. Add one there with a game in it, then check again. Hiding only applies to platforms this library knows."
        data-testid="platforms-empty"
      >
        <button class="btn" type="button" @click="platformsQuery.refetch()">Check again</button>
      </EmptyState>
    </div>

    <div class="card" style="margin-top:16px">
      <h3>Hardware profile</h3>
      <p class="sub">Detected: {{ hardware.detected || 'unknown' }} · in use: {{ hardware.tier || 'desktop' }}.</p>
      <p class="hint">
        The suggestion above comes from a table of what RetroArch cores manage on each device.
        It is a guess with a checkbox: nothing is hidden until you confirm it.
      </p>
    </div>
  </div>
</template>