<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import type { Rom } from '@/api/types'
import { useGameMenu } from '@/composables/useGameMenu'
import { useRomWrites } from '@/composables/useRomWrites'
import { fmtBytes, hltbLabel, installLabel, ratingLabel, releaseDate, tableDate, timeAgo } from '@/lib/format'
import { gameState, romRoute } from '@/lib/rom'
import AppIcon from '../ui/AppIcon.vue'
import PlatformNameIcon from '../ui/PlatformNameIcon.vue'
import CoverImage from '../ui/CoverImage.vue'
import PlayControl from './PlayControl.vue'

/** How many language/region pills fit before the overflow chip. */
const PILLS_VISIBLE = 1

const props = withDefaults(defineProps<{
  rom: Rom
  showPlay?: boolean
  showPlatform?: boolean
  playedAt?: string
}>(), {
  showPlay: true,
  showPlatform: true,
  playedAt: '',
})

const router = useRouter()
const menu = useGameMenu()
const writes = useRomWrites()
const state = computed(() => gameState(props.rom))

// The heart flips only after RomM accepts the write, so a refused request
// never leaves the list claiming a favourite the account does not have.
const favorite = ref(Boolean(props.rom.favorite))
watch(() => props.rom.favorite, (value) => { favorite.value = Boolean(value) })

const filename = computed(() => props.rom.fs_name || props.rom.file_name || '')
const platformName = computed(() => props.rom.platform_name || props.rom.platform_fs_slug || '—')
const added = computed(() => tableDate(props.rom.created_at))
const released = computed(() => releaseDate(props.rom.first_release_date))
const rating = computed(() => ratingLabel(props.rom.average_rating))
const length = computed(() => hltbLabel(props.rom.hltb_main_story))
const languages = computed(() => props.rom.languages || [])
const regions = computed(() => props.rom.regions || [])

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

async function toggleFavorite(event: MouseEvent): Promise<void> {
  event.preventDefault()
  event.stopPropagation()
  const next = !favorite.value
  const ok = await writes.setFavorite(props.rom, next)
  if (ok) favorite.value = next
}

function open(event: Event): void {
  if ((event.target as HTMLElement | null)?.closest('[data-stop]')) return
  void router.push(romRoute(props.rom))
}
</script>

<template>
  <article
    class="game-card game-row"
    :class="{ installing: state.installing || rom.installing }"
    :data-rom="rom.id"
    role="row"
    @click="open"
    @contextmenu="openMenu"
  >
    <div class="row-title" role="rowheader">
      <CoverImage :rom="rom" class-name="row-cover">
        <span
          v-if="state.installed"
          class="row-cover-state installed"
          role="img"
          aria-label="Installed"
        >
          <AppIcon name="check" :size="11" />
        </span>
        <span
          v-else-if="state.installing"
          class="row-cover-state installing"
          role="img"
          :aria-label="`Installing: ${installLabel(state.job)}`"
        >
          <span class="spinner" aria-hidden="true" />
        </span>
      </CoverImage>
      <div class="row-title-text">
        <h3 class="game-name">
          <RouterLink class="game-name-link" :to="romRoute(rom)" data-stop>{{ rom.name }}</RouterLink>
        </h3>
        <div class="row-file-line">
          <span class="row-filename" :title="filename">{{ filename }}</span>
          <span v-if="playedAt" class="row-played">
            <AppIcon name="clock" :size="11" aria-hidden="true" /> {{ timeAgo(playedAt) }}
          </span>
        </div>
      </div>
    </div>

    <div v-if="showPlatform" class="row-cell row-platform" role="cell">
      <PlatformNameIcon :slug="rom.platform_fs_slug || rom.platform_slug" :size="18" />
      <span class="row-platform-name" :title="platformName">{{ platformName }}</span>
    </div>

    <div class="row-cell row-num" role="cell">{{ rom.size ? fmtBytes(rom.size) : '—' }}</div>
    <div class="row-cell row-num" role="cell">{{ added }}</div>
    <div class="row-cell row-num" role="cell">{{ released }}</div>
    <div class="row-cell row-num" role="cell">{{ rating }}</div>
    <div class="row-cell row-num" role="cell">{{ length }}</div>

    <div class="row-cell row-pills-cell" role="cell">
      <div
        v-if="languages.length"
        class="row-pills"
        role="group"
        :title="languages.join(', ')"
        :aria-label="`Languages: ${languages.join(', ')}`"
      >
        <span
          v-for="item in languages.slice(0, PILLS_VISIBLE)"
          :key="item"
          class="row-pill"
          aria-hidden="true"
        >{{ item }}</span>
        <span v-if="languages.length > PILLS_VISIBLE" class="row-pill more" aria-hidden="true">
          +{{ languages.length - PILLS_VISIBLE }}
        </span>
      </div>
    </div>
    <div class="row-cell row-pills-cell" role="cell">
      <div
        v-if="regions.length"
        class="row-pills"
        role="group"
        :title="regions.join(', ')"
        :aria-label="`Regions: ${regions.join(', ')}`"
      >
        <span
          v-for="item in regions.slice(0, PILLS_VISIBLE)"
          :key="item"
          class="row-pill"
          aria-hidden="true"
        >{{ item }}</span>
        <span v-if="regions.length > PILLS_VISIBLE" class="row-pill more" aria-hidden="true">
          +{{ regions.length - PILLS_VISIBLE }}
        </span>
      </div>
    </div>

    <div class="row-actions" role="cell" data-stop @click.stop>
      <PlayControl :rom="rom" :show-play="showPlay" />
      <button
        class="row-icon-btn row-fav"
        :class="{ on: favorite }"
        type="button"
        :title="favorite ? 'Remove from Favorites' : 'Add to Favorites'"
        :aria-label="favorite ? `Remove ${rom.name} from Favorites` : `Add ${rom.name} to Favorites`"
        :aria-pressed="favorite"
        @click="toggleFavorite"
      >
        <AppIcon :name="favorite ? 'heart-filled' : 'heart'" :size="16" />
      </button>
      <button
        class="row-icon-btn row-more"
        type="button"
        :aria-label="`Actions for ${rom.name}`"
        aria-haspopup="menu"
        @click="openMore"
      >
        <AppIcon name="more" :size="16" />
      </button>
    </div>
  </article>
</template>
