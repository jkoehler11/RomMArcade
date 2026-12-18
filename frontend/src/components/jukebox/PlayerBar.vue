<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch, watchEffect } from 'vue'
import { usePlayer } from '@/composables/usePlayer'
import { useStatusStore } from '@/composables/useStatus'
import AppIcon from '../ui/AppIcon.vue'

const player = usePlayer()
const status = useStatusStore()
const blocked = computed(() => !status.jukeboxReady.value)
const { hasQueue, playing, shuffle, repeat, position, duration, volume, label, queue } = player
const played = computed(() => (player.duration.value ? (player.position.value / player.duration.value) * 100 : 0))
const current = computed(() => player.current.value)
// Session-scoped like Activities: a restart shows the bar again (#526).
const minimized = ref(false)
const minimizeBtn = ref<HTMLButtonElement | null>(null)
const pillBtn = ref<HTMLButtonElement | null>(null)

function minimize(): void {
  minimized.value = true
  void nextTick(() => pillBtn.value?.focus())
}

function restore(): void {
  minimized.value = false
  void nextTick(() => minimizeBtn.value?.focus())
}

// New work must not start behind a pill.  Changing track inside the same
// queue does not replace the queue array, so it leaves the bar folded.
watch(() => player.queue.value, () => {
  if (minimized.value) minimized.value = false
})

// The bar is on every page, so it is the one place that can tell the service
// what is loaded and start answering the desktop's media keys before the first
// Play - a widget that only wakes up on a play event cannot send one.
onMounted(() => player.startBridge())

function clock(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return '0:00'
  const whole = Math.floor(seconds)
  const minutes = Math.floor(whole / 60)
  return `${minutes}:${String(whole % 60).padStart(2, '0')}`
}

watchEffect(() => {
  document.body.classList.toggle('has-player', player.hasQueue.value && !minimized.value)
})
</script>

<template>
  <div v-if="hasQueue && !minimized" class="jukebox-bar">
    <div class="jukebox-cover">
      <img v-if="current?.cover" :src="String(current.cover)" alt="">
      <div v-else class="jukebox-cover-empty"><AppIcon name="music" :size="20" /></div>
    </div>
    <div class="jukebox-meta">
      <div class="jukebox-title" :title="current?.title">{{ current?.title || 'Nothing playing' }}</div>
      <div class="jukebox-artist">{{ current?.artist || current?.album || '' }}</div>
      <div class="jukebox-queue">{{ label || `${queue.length} tracks` }}</div>
    </div>
    <div class="jukebox-controls">
      <button class="jukebox-btn" type="button" title="Previous" aria-label="Previous" @click="player.previous()">
        <AppIcon name="prev" :size="15" />
      </button>
      <button
        class="jukebox-btn primary"
        type="button"
        :disabled="blocked"
        :title="blocked ? 'Jukebox needs GStreamer plugins before it can play' : playing ? 'Pause' : 'Play'"
        :aria-label="playing ? 'Pause' : 'Play'"
        @click="player.toggle()"
      >
        <AppIcon :name="playing ? 'pause' : 'play'" :size="16" />
      </button>
      <button class="jukebox-btn" type="button" title="Next" aria-label="Next" @click="player.next()">
        <AppIcon name="next" :size="15" />
      </button>
      <button class="jukebox-btn" :class="{ on: shuffle }" type="button" title="Shuffle" aria-label="Shuffle" @click="player.toggleShuffle()">
        <AppIcon name="shuffle" :size="14" />
      </button>
      <button class="jukebox-btn" :class="{ on: repeat !== 'off' }" type="button" :title="repeat === 'one' ? 'Repeat this track' : repeat === 'all' ? 'Repeat the queue' : 'Repeat off'" aria-label="Repeat" @click="player.cycleRepeat()">
        <AppIcon :name="repeat === 'one' ? 'repeat-one' : 'repeat'" :size="14" />
      </button>
    </div>
    <div class="jukebox-line">
      <span class="jukebox-time">{{ clock(position) }}</span>
      <input
        class="jukebox-seek"
        type="range"
        min="0"
        :max="duration || 0"
        step="0.5"
        :value="position"
        :style="{ '--played': `${played}%` }"
        aria-label="Seek"
        @input="player.seek(Number(($event.target as HTMLInputElement).value))"
      >
      <span class="jukebox-time">{{ clock(duration) }}</span>
    </div>
    <div class="jukebox-extras">
      <button class="jukebox-btn" :class="{ on: current?.favorite }" type="button" title="Star this track" aria-label="Star this track" @click="player.star()">
        <AppIcon name="star" :size="14" />
      </button>
      <input
        class="jukebox-volume"
        type="range"
        min="0"
        max="1"
        step="0.01"
        :value="volume"
        aria-label="Volume"
        @input="player.setVolume(Number(($event.target as HTMLInputElement).value))"
      >
      <button
        ref="minimizeBtn"
        class="jukebox-btn"
        type="button"
        title="Minimize the player; the music keeps playing"
        aria-label="Minimize the player"
        @click="minimize"
      >
        <AppIcon name="minus" :size="15" />
      </button>
      <button class="jukebox-btn" type="button" title="Close the player (stops playback; the queue stays)" aria-label="Close the player (stops playback; the queue stays)" @click="player.closeBar()">
        <AppIcon name="close" :size="14" />
      </button>
    </div>
  </div>
  <button
    v-else-if="hasQueue"
    ref="pillBtn"
    class="jukebox-pill"
    type="button"
    aria-label="Show the player"
    title="Show the player"
    @click="restore"
  >
    <AppIcon name="music" :size="15" />
    <span class="pill-label">{{ current?.title || 'Jukebox' }}</span>
    <span v-if="playing" class="pill-dot" aria-hidden="true" />
  </button>
</template>
