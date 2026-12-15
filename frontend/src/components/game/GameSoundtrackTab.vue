<script setup lang="ts">
import { computed } from 'vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { useConfirm } from 'primevue/useconfirm'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { RomDetail, Track } from '@/api/types'
import { useStatusStore } from '@/composables/useStatus'
import { usePlayer } from '@/composables/usePlayer'
import { useToasts } from '@/composables/useToasts'
import { fmtMinutes } from '@/lib/format'
import AppIcon from '../ui/AppIcon.vue'
import EmptyState from '../ui/EmptyState.vue'
import JukeboxAudioNotice from '../jukebox/JukeboxAudioNotice.vue'

const props = defineProps<{ rom: RomDetail }>()
const confirm = useConfirm()
const queryClient = useQueryClient()
const player = usePlayer()
const status = useStatusStore()
const toasts = useToasts()
const blocked = computed(() => !status.jukeboxReady.value)

const tracksQuery = useQuery({
  queryKey: computed(() => keys.romSoundtracks(props.rom.id)),
  queryFn: () => api.romSoundtracks(props.rom.id),
  staleTime: 60_000,
})

const tracks = computed<Track[]>(() =>
  (tracksQuery.data.value?.files || []).map((file) => ({ ...file, id: Number(file.file_id || file.id || 0) })),
)
const totalSeconds = computed(() => tracks.value.reduce((sum, track) => sum + (Number(track.duration) || 0), 0))
const currentId = computed(() => Number(player.current.value?.id || 0))

function clock(seconds: number | undefined): string {
  const value = Number(seconds) || 0
  if (!value) return '—'
  return `${Math.floor(value / 60)}:${String(Math.floor(value % 60)).padStart(2, '0')}`
}

function play(start = 0, shuffle = false): void {
  if (blocked.value) return
  if (shuffle) player.shuffle.value = true
  else player.shuffle.value = false
  void player.playQueue(tracks.value, start, props.rom.name)
}

function playTrack(track: Track): void {
  if (blocked.value) return
  const index = tracks.value.findIndex((entry) => entry.id === track.id)
  void player.playQueue(tracks.value, Math.max(0, index), props.rom.name)
}

function remove(track: Track): void {
  const fileId = Number(track.rom_file_id || track.id)
  confirm.require({
    message: `Delete ${track.title || track.file_name || 'this track'} from RomM?`,
    header: 'Delete soundtrack file',
    icon: 'pi pi-exclamation-triangle',
    acceptLabel: 'Delete',
    rejectLabel: 'Cancel',
    acceptClass: 'p-button-danger',
    accept: async () => {
      try {
        await api.deleteSoundtrack(props.rom.id, fileId)
        toasts.toast('Track deleted', 'good')
        await queryClient.invalidateQueries({ queryKey: keys.romSoundtracks(props.rom.id) })
      } catch (error) {
        toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
      }
    },
  })
}

async function star(track: Track): Promise<void> {
  try {
    await api.favoriteTracks([Number(track.rom_file_id || track.id)], !track.favorite)
    await queryClient.invalidateQueries({ queryKey: keys.romSoundtracks(props.rom.id) })
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  }
}
</script>

<template>
  <div class="soundtrack-tab">
    <p v-if="tracksQuery.isPending.value" class="note">Reading the soundtrack…</p>
    <EmptyState
      v-else-if="!tracks.length"
      glyph="music"
      title="No soundtrack on RomM"
      body="A soundtrack lives in a soundtrack/ folder next to the game. Add one on the Jukebox page and it appears here."
    >
      <RouterLink class="btn primary" to="/jukebox">Open the Jukebox</RouterLink>
    </EmptyState>
    <template v-else>
      <JukeboxAudioNotice compact />
      <div class="soundtrack-head">
        <div class="grow">
          <div class="saves-title">Soundtrack <span class="chip">{{ tracks.length }} tracks</span> <span class="chip">{{ fmtMinutes(totalSeconds) }}</span></div>
          <p class="note">RomM reads tags and serves the files; the player bar follows the queue across pages.</p>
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
          <span class="jukebox-index">{{ track.disc && Number(track.disc) > 1 ? `${track.disc}-${index + 1}` : index + 1 }}</span>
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
            <div class="jukebox-track-sub">{{ [track.artist, track.album, track.year].filter(Boolean).join(' · ') }}</div>
          </div>
          <button class="jukebox-btn" :class="{ on: track.favorite }" type="button" title="Star this track" @click.stop="star(track)">
            <AppIcon name="star" :size="13" />
          </button>
          <span class="jukebox-duration">{{ clock(track.duration) }}</span>
          <button class="icon-btn danger" type="button" title="Delete this file" @click.stop="remove(track)">
            <AppIcon name="trash" :size="13" />
          </button>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.soundtrack-head { display: flex; gap: 16px; align-items: flex-start; flex-wrap: wrap; padding: 4px 0 14px; border-bottom: 1px solid var(--line-soft); margin-bottom: 12px; }
.saves-title { display: flex; align-items: center; gap: 8px; font-weight: 700; font-size: 16px; }
.jukebox-track { cursor: pointer; }
</style>
