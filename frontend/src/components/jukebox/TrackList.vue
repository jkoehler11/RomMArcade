<script setup lang="ts">
import { computed } from 'vue'
import type { Track } from '@/api/types'
import { useStatusStore } from '@/composables/useStatus'
import { usePlayer } from '@/composables/usePlayer'
import { fmtMinutes } from '@/lib/format'
import AppIcon from '../ui/AppIcon.vue'

const props = withDefaults(defineProps<{
  tracks: Track[]
  label?: string
  deletable?: boolean
  showAlbum?: boolean
}>(), { label: '', deletable: false, showAlbum: true })

const emit = defineEmits<{ delete: [track: Track]; star: [track: Track] }>()
const player = usePlayer()
const status = useStatusStore()
const blocked = computed(() => !status.jukeboxReady.value)

const total = computed(() => props.tracks.reduce((sum, track) => sum + (Number(track.duration) || 0), 0))
const currentId = computed(() => Number(player.current.value?.id || 0))

function clock(seconds: number | undefined): string {
  const value = Number(seconds) || 0
  if (!value) return '—'
  return `${Math.floor(value / 60)}:${String(Math.floor(value % 60)).padStart(2, '0')}`
}

function play(start = 0, shuffle = false): void {
  if (blocked.value) return
  player.shuffle.value = shuffle
  void player.playQueue(props.tracks, start, props.label)
}

function playTrack(track: Track): void {
  if (blocked.value) return
  const index = props.tracks.findIndex((entry) => entry.id === track.id)
  void player.playQueue(props.tracks, Math.max(0, index), props.label)
}

async function star(track: Track): Promise<void> {
  emit('star', track)
  await player.star(track)
}
</script>

<template>
  <div class="track-list-block min-w-0">
    <div class="jukebox-selection-head flex flex-wrap items-end justify-between gap-3">
      <div class="grow">
        <h2 class="section-title" style="margin:0">{{ label || 'Tracks' }}</h2>
        <p class="note">{{ tracks.length }} track{{ tracks.length === 1 ? '' : 's' }} · {{ fmtMinutes(total) }}</p>
      </div>
      <div class="row">
        <button
          class="btn primary"
          type="button"
          :disabled="blocked"
          :title="blocked ? 'Jukebox needs GStreamer plugins before it can play' : undefined"
          @click="play(0, false)"
        ><AppIcon name="play" /> Play all</button>
        <button
          class="btn"
          type="button"
          :disabled="blocked"
          :title="blocked ? 'Jukebox needs GStreamer plugins before it can play' : undefined"
          @click="play(0, true)"
        ><AppIcon name="shuffle" /> Shuffle</button>
      </div>
    </div>

    <div class="jukebox-tracks">
      <div
        v-for="(track, index) in tracks"
        :key="track.id"
        class="jukebox-track"
        :class="{ current: Number(track.id) === currentId }"
        @click="playTrack(track)"
      >
        <span class="jukebox-index">{{ index + 1 }}</span>
        <button
          class="jukebox-row-play"
          type="button"
          :disabled="blocked"
          :title="blocked ? 'Jukebox needs GStreamer plugins before it can play' : undefined"
          :aria-label="`Play ${track.title || 'track'}`"
          @click.stop="playTrack(track)"
        >
          <AppIcon :name="Number(track.id) === currentId && player.playing.value ? 'pause' : 'play'" :size="13" />
        </button>
        <div class="jukebox-track-main">
          <div class="jukebox-track-title">{{ track.title || track.file_name || 'Untitled track' }}</div>
          <div class="jukebox-track-sub">
            {{ [track.artist, showAlbum ? (track.album || track.game) : '', track.year].filter(Boolean).join(' · ') }}
          </div>
        </div>
        <button class="jukebox-btn" :class="{ on: track.favorite }" type="button" title="Star this track" @click.stop="star(track)">
          <AppIcon name="star" :size="13" />
        </button>
        <span class="jukebox-duration">{{ clock(track.duration) }}</span>
        <button v-if="deletable" class="icon-btn danger" type="button" title="Delete this file" @click.stop="emit('delete', track)">
          <AppIcon name="trash" :size="13" />
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.jukebox-track { cursor: pointer; }
</style>
