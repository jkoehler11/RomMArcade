<script setup lang="ts">
/**
 * The highlighted game's own video, over its banner.
 *
 * It is unseen until frames arrive, so a slow server or a clip this machine
 * can't decode leaves the banner as it was.
 */
import { onBeforeUnmount, onMounted, ref } from 'vue'

const props = defineProps<{ src: string; sound: boolean }>()
const emit = defineEmits<{ playing: [on: boolean] }>()
const player = ref<HTMLVideoElement | null>(null)
const playing = ref(false)
const shape = ref(16 / 9)

function show(on: boolean): void {
  playing.value = on
  emit('playing', on)
}

function measure(): void {
  const { videoWidth, videoHeight } = player.value ?? {}
  if (videoWidth && videoHeight) shape.value = videoWidth / videoHeight
}

onMounted(async () => {
  const video = player.value
  if (!video) return
  // The attribute alone doesn't mute an element Vue made.
  video.muted = !props.sound
  try {
    await video.play()
  } catch {
    // An engine may refuse sound nobody pressed anything for: play without.
    if (!video.isConnected || video.muted || video.error) return
    video.muted = true
    await video.play().catch(() => {})
  }
})
// An element that is only dropped can go on downloading, and sounding.
onBeforeUnmount(() => {
  const video = player.value
  if (!video) return
  video.pause()
  video.removeAttribute('src')
  video.load()
})
</script>

<template>
  <video
    ref="player"
    class="bp-video"
    :class="{ playing }"
    :style="{ '--shape': shape }"
    :src="src"
    loop
    playsinline
    disablepictureinpicture
    disableremoteplayback
    preload="auto"
    tabindex="-1"
    @loadedmetadata="measure"
    @playing="show(true)"
    @error="show(false)"
  />
</template>
