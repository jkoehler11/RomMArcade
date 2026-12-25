<script setup lang="ts">
/** Whether Big Picture plays the highlighted game's video, and with its sound. */
import { computed, onMounted, ref } from 'vue'
import ToggleSwitch from 'primevue/toggleswitch'
import { api } from '@/api/client'
import type { ScreenScraperStatus } from '@/api/types'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'

const status = useStatusStore()
const toasts = useToasts()
const busy = ref(false)
const videos = computed(() => status.config.value?.ui?.big_picture_videos !== false)
const sound = computed(() => Boolean(status.config.value?.ui?.big_picture_video_sound))
/** Linux plays through GStreamer, which can lack the pieces. */
const lacking = computed(() => status.jukebox.value.video === false)
const packages = computed(() => (status.jukebox.value.missing_packages || []).join(', ') || 'the GStreamer libav plugins')

/** Why a scan in RomM brings no videos from ScreenScraper. */
const SCRAPER: Partial<Record<ScreenScraperStatus['state'], string>> = {
  off: 'RomM has no ScreenScraper account, so scans can\'t get videos from there. Add one in RomM\'s settings.',
  credentials: 'RomM can\'t use ScreenScraper, so scans get no videos from there. It was built without ScreenScraper\'s developer credentials: set SCREENSCRAPER_DEV_ID and SCREENSCRAPER_DEV_PASSWORD for it, or use the official RomM image.',
  unreachable: 'ScreenScraper refuses RomM or doesn\'t answer, so scans get no videos from there now. Check the ScreenScraper account in RomM.',
}
const scraper = ref('')
onMounted(async () => {
  try {
    scraper.value = SCRAPER[(await api.screenscraper()).state] ?? ''
  } catch { /* The rest of the card works without it. */ }
})

async function save(ui: Record<string, boolean>): Promise<void> {
  busy.value = true
  try {
    await status.saveConfig({ ui })
    toasts.toast('Saved. Big Picture uses it the next time it opens.', 'good')
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="card bp-video-card">
    <div class="card-head">
      <div class="grow">
        <h3>Game videos</h3>
        <p class="sub">Big Picture plays a game's video when you stay on it in a list. Games without one keep their banner.</p>
      </div>
    </div>
    <label class="video-toggle">
      <ToggleSwitch :model-value="videos" :disabled="busy" data-test="big-picture-videos" @update:model-value="(on) => save({ big_picture_videos: Boolean(on) })" />
      <span>Play game videos</span>
    </label>
    <label class="video-toggle">
      <ToggleSwitch :model-value="sound" :disabled="busy || !videos" data-test="big-picture-video-sound" @update:model-value="(on) => save({ big_picture_video_sound: Boolean(on) })" />
      <span>Play their sound</span>
    </label>
    <p v-if="lacking" class="note">This computer can't play videos yet. Install {{ packages }}, then restart RomMArcade.</p>
    <p v-if="scraper" class="note" data-test="screenscraper-note">{{ scraper }} Videos from ES-DE or LaunchBox don't need it.</p>
    <p class="hint">The videos come from RomM, which doesn't collect them by default. To get them, add <code>video_normalized</code> to <code>scan.media</code> in RomM's <code>config.yml</code> and scan again.</p>
  </div>
</template>

<style scoped>
.bp-video-card { margin-bottom: 16px; }
.video-toggle { display: flex; align-items: center; gap: 10px; margin-top: 14px; font-size: 14px; }
.hint { margin-top: 14px; }
</style>
