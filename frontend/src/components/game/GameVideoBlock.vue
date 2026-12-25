<script setup lang="ts">
/**
 * The Overview's gameplay video, when RomM keeps one for the game.
 *
 * Nothing is read from RomM until it is played.
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { RomDetail } from '@/api/types'
import { usePlayer } from '@/composables/usePlayer'
import { useRomActions } from '@/composables/useRomActions'
import { useStatusStore } from '@/composables/useStatus'
import AppIcon from '../ui/AppIcon.vue'

const props = defineProps<{ rom: RomDetail }>()
const music = usePlayer()
const actions = useRomActions()
const status = useStatusStore()

const element = ref<HTMLVideoElement | null>(null)
const failed = ref(false)
/** The banner fills the frame; the video is then shown whole. */
const begun = ref(false)
watch(() => props.rom.video, () => {
  failed.value = false
  begun.value = false
})

/** Playing without the decoders can freeze the window on Linux. */
const lacking = computed(() => status.jukebox.value.video === false)
const packages = computed(() => (status.jukebox.value.missing_packages || []).join(', ') || 'the GStreamer libav plugins')

/** One sound at a time. */
function started(): void {
  begun.value = true
  if (music.playing.value) void music.toggle()
}
watch(music.playing, (on) => { if (on) element.value?.pause() })
watch(() => actions.isBusy(props.rom.id), (starting) => { if (starting) element.value?.pause() })

// An element that is only dropped can go on downloading, and sounding.
watch(element, (_, old) => { if (old) release(old) })
onBeforeUnmount(() => { if (element.value) release(element.value) })
function release(video: HTMLVideoElement): void {
  video.pause()
  video.removeAttribute('src')
  video.load()
}
</script>

<template>
  <section v-if="rom.video" class="video-block" aria-label="Video">
    <h2 class="section-title"><AppIcon name="play" /> Video</h2>
    <p v-if="lacking" class="note">This computer can't play videos yet. Install {{ packages }}, then restart RomMArcade.</p>
    <p v-else-if="failed" class="note">This video didn't play. RomM may no longer have the file.</p>
    <video
      v-else
      ref="element"
      :key="rom.video"
      class="game-video"
      :class="{ begun }"
      :src="rom.video"
      :poster="rom.hero || undefined"
      :aria-label="`Gameplay video of ${rom.name}`"
      controls
      playsinline
      preload="none"
      @play="started"
      @error="failed = true"
    />
  </section>
</template>

<style scoped>
.video-block { margin: 26px 0 24px; }
.video-block .section-title { margin: 0 0 12px; }
.game-video { display: block; width: 100%; max-width: 860px; aspect-ratio: 16 / 9; border: 1px solid var(--line); border-radius: 10px; background: #000; object-fit: cover; }
.game-video.begun { object-fit: contain; }
.game-video:focus-visible { outline: 2px solid var(--accent, var(--cyan)); outline-offset: 2px; }
</style>
