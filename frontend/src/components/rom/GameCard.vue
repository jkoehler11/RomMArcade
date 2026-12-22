<script setup lang="ts">
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import type { Rom } from '@/api/types'
import { useGameMenu } from '@/composables/useGameMenu'
import { fmtBytes, installLabel, timeAgo } from '@/lib/format'
import { gameState, romRoute } from '@/lib/rom'
import AppIcon from '../ui/AppIcon.vue'
import PlatformNameIcon from '../ui/PlatformNameIcon.vue'
import CoverImage from './../ui/CoverImage.vue'
import PlayControl from './PlayControl.vue'

const props = withDefaults(defineProps<{
  rom: Rom
  showPlay?: boolean
  eager?: boolean
  playedAt?: string
}>(), { showPlay: true, eager: false, playedAt: '' })

const router = useRouter()
const menu = useGameMenu()
const state = computed(() => gameState(props.rom))
const installPct = computed(() => Math.max(0, Math.min(100, Math.round(Number(state.value.job?.progress || 0) * 100))))

function openMenu(event: MouseEvent): void {
  event.preventDefault()
  event.stopPropagation()
  menu.openFromPointer(props.rom, event)
}

function openMore(event: MouseEvent): void {
  event.preventDefault()
  event.stopPropagation()
  menu.openFromButton(props.rom, event.currentTarget as HTMLElement)
}

function open(event: Event): void {
  const target = event.target as HTMLElement | null
  if (target?.closest('[data-stop]')) return
  void router.push(romRoute(props.rom))
}

function onKey(event: KeyboardEvent): void {
  if (event.key !== 'Enter' && event.key !== ' ') return
  event.preventDefault()
  void router.push(romRoute(props.rom))
}

const subtitle = computed(() => props.rom.platform_name || props.rom.platform_fs_slug || 'Unknown')
</script>

<template>
  <article
    class="game-card"
    :class="{ installing: state.installing || rom.installing }"
    :data-rom="rom.id"
    tabindex="0"
    role="link"
    :aria-label="rom.name"
    @click="open"
    @keydown="onKey"
    @contextmenu="openMenu"
  >
    <CoverImage :rom="rom" size="small" :loading="eager ? 'eager' : 'lazy'">
      <PlayControl :rom="rom" :show-play="showPlay" />
      <span v-if="state.installed" class="card-badge">
        <AppIcon name="check" :size="11" /> Installed
      </span>
      <span v-else-if="state.installing" class="card-badge installing">
        <span class="spinner" aria-hidden="true" /> {{ installLabel(state.job) }}
      </span>
      <span v-if="state.installing" class="card-progress" aria-hidden="true">
        <i :style="{ width: `${installPct}%` }" />
      </span>
      <button
        class="card-more"
        type="button"
        data-stop
        :aria-label="`Actions for ${rom.name}`"
        aria-haspopup="menu"
        @click="openMore"
      >
        <AppIcon name="more" :size="15" />
      </button>
    </CoverImage>
    <div class="meta">
      <h3 class="game-name">{{ rom.name }}</h3>
      <p class="game-sub">
        <span class="name-line">
          <PlatformNameIcon :slug="rom.platform_fs_slug || rom.platform_slug" :size="15" />
          <span>{{ subtitle }}</span>
        </span>
        <!-- One fact fits beside the platform: when it was played, or its size. -->
        <span v-if="playedAt" class="played">{{ timeAgo(playedAt) }}</span>
        <span v-else class="size">{{ rom.size ? fmtBytes(rom.size) : '' }}</span>
      </p>
    </div>
  </article>
</template>
