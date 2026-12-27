<script setup lang="ts">
/**
 * A game's own video, over its banner: again and again, or `once`.
 *
 * It is unseen until frames arrive, so a slow server or a clip this machine
 * can't decode leaves the banner as it was.  An engine without a decoder for the
 * picture says it is playing all the same, and plays the sound: the size it never
 * learns gives it away.
 */
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useTimeoutFn } from '@vueuse/core'

const props = defineProps<{ src: string; sound: boolean; once?: boolean }>()
const emit = defineEmits<{ playing: [on: boolean]; ended: [] }>()
const player = ref<HTMLVideoElement | null>(null)
const playing = ref(false)
/**
 * WebKitGTK can learn a video's size after `loadedmetadata`, and goes on drawing
 * it 2:1, the shape of one it knows nothing of, until its box changes.  Starting
 * from that shape, any other is a change.
 */
const shape = ref(2)

/**
 * On Linux an element's mute is the app's own in the desktop's volume control,
 * both ways.  Whoever changes it there means it for the next game's video too:
 * it holds until the app closes or the setting is changed.
 */
const CHOICE = 'rommarcade.videoSound'

function wantsSound(): boolean {
  try {
    const choice = JSON.parse(sessionStorage.getItem(CHOICE) || '{}') as { setting?: boolean; sound?: boolean }
    if (choice.setting === props.sound) return Boolean(choice.sound)
    sessionStorage.removeItem(CHOICE)
  } catch {
    /* the setting it is */
  }
  return props.sound
}

/** What this page set last; anything else was set in the desktop. */
let muted = true
function mute(video: HTMLVideoElement, on: boolean): void {
  muted = on
  video.muted = on
}

function heard(): void {
  const video = player.value
  if (!video || video.muted === muted) return
  muted = video.muted
  sessionStorage.setItem(CHOICE, JSON.stringify({ setting: props.sound, sound: !muted }))
}

function show(on: boolean): void {
  playing.value = on
  emit('playing', on)
}

/** How long a clip may sound before its picture has a size. */
const PICTURE_MS = 1500
const { start: awaitPicture, stop: pictureCame } = useTimeoutFn(() => player.value?.pause(), PICTURE_MS, { immediate: false })
let started = false

function measure(): void {
  const { videoWidth, videoHeight } = player.value ?? {}
  if (!videoWidth || !videoHeight) return
  shape.value = videoWidth / videoHeight
  pictureCame()
  if (started) show(true)
}

function begun(): void {
  started = true
  if (player.value?.videoWidth) measure()
  else awaitPicture()
}

function failed(): void {
  started = false
  pictureCame()
  show(false)
}

onMounted(async () => {
  const video = player.value
  if (!video) return
  // The attribute alone doesn't mute an element Vue made.
  mute(video, !wantsSound())
  try {
    await video.play()
  } catch {
    // An engine may refuse sound nobody pressed anything for: play without.
    if (!video.isConnected || video.muted || video.error) return
    mute(video, true)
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
    :loop="!once"
    playsinline
    disablepictureinpicture
    disableremoteplayback
    preload="auto"
    tabindex="-1"
    @loadedmetadata="measure"
    @resize="measure"
    @playing="begun"
    @volumechange="heard"
    @ended="emit('ended')"
    @error="failed"
  />
</template>
