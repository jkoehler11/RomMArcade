<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import type { Rom } from '@/api/types'
import { fmtBytes, timeAgo } from '@/lib/format'
import { gameState, romRoute } from '@/lib/rom'
import AppIcon from '../ui/AppIcon.vue'
import CoverImage from '../ui/CoverImage.vue'
import PlayControl from './PlayControl.vue'
import RomBadges from './RomBadges.vue'

const props = withDefaults(defineProps<{ rom: Rom; showPlay?: boolean; playedAt?: string }>(), {
  showPlay: true,
  playedAt: '',
})

const router = useRouter()
const state = computed(() => gameState(props.rom))

function open(event: Event): void {
  if ((event.target as HTMLElement | null)?.closest('[data-stop]')) return
  void router.push(romRoute(props.rom))
}

function onKey(event: KeyboardEvent): void {
  if (event.key !== 'Enter' && event.key !== ' ') return
  event.preventDefault()
  void router.push(romRoute(props.rom))
}
</script>

<template>
  <article
    class="game-card game-row"
    :class="{ installing: state.installing || rom.installing }"
    :data-rom="rom.id"
    tabindex="0"
    role="link"
    :aria-label="rom.name"
    @click="open"
    @keydown="onKey"
  >
    <CoverImage :rom="rom" class-name="row-cover" />
    <div class="row-body">
      <h3 class="game-name">{{ rom.name }}</h3>
      <p class="game-sub">
        <span>{{ rom.platform_name || rom.platform_fs_slug || 'Unknown' }}</span>
        <span class="size">{{ rom.size ? fmtBytes(rom.size) : '' }}</span>
        <span v-if="playedAt" class="played">{{ timeAgo(playedAt) }}</span>
      </p>
      <RomBadges :rom="rom" />
    </div>
    <div class="row-side">
      <PlayControl :rom="rom" :show-play="showPlay" />
      <span class="row-go" aria-hidden="true"><AppIcon name="arrow" /></span>
    </div>
  </article>
</template>
