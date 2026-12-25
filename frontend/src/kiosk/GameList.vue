<script setup lang="ts">
/**
 * One platform's games: the list on one side, the highlighted game on the other.
 */
import { computed } from 'vue'
import type { InstallJob, Rom } from '@/api/types'
import PlatformArt from '@/components/ui/PlatformArt.vue'
import { plural } from '@/lib/format'
import GameInfo from './GameInfo.vue'
import type { ShelfEntry } from './shelf'
import { imageUrl, type Theme } from './theme'

export type ListTab = 'installed' | 'missing'

const props = defineProps<{
  entry: ShelfEntry
  /** The games of the tab that is up. */
  games: Rom[]
  tab: ListTab
  /** A locked cabinet and the lists across platforms have one tab, unnamed. */
  tabs: boolean
  tabKeys: [string, string]
  selected: number
  theme: Theme
  loading: boolean
  failed: boolean
  jobs: Map<number, InstallJob>
  /** Whether the highlighted game's video may play now, and how. */
  videos: boolean
  sound: boolean
}>()
const emit = defineEmits<{ select: [id: number]; act: [rom: Rom]; menu: [rom: Rom]; tab: [tab: ListTab]; back: []; retry: [] }>()

const game = computed(() => props.games.find((rom) => rom.id === props.selected) ?? props.games[0])
const place = computed(() => props.games.findIndex((rom) => rom.id === game.value?.id) + 1)
const facts = computed(() => [props.entry.released.slice(0, 4), props.tabs ? '' : plural(props.entry.count, 'game')].filter(Boolean).join(' · '))
const art = computed(() => imageUrl(props.theme, 'platform', props.entry.keys))
const backdrop = computed(() => imageUrl(props.theme, 'platformBackground', props.entry.keys))
/** The console's own colours, spread out behind it. */
const glow = computed(() => (props.entry.platform && !props.entry.color ? `/api/platform-icon/${encodeURIComponent(props.entry.platform.slug || props.entry.platform.fs_slug || '')}` : ''))
const missingCount = computed(() => (props.tab === 'missing' && !props.loading && !props.failed ? props.games.length : props.entry.missing))

function progress(rom: Rom): string {
  const job = props.jobs.get(rom.id)
  if (!job) return props.entry.kind === 'platform' ? '' : String(rom.platform_name || rom.platform_fs_slug || '')
  return job.status === 'downloading' ? `${Math.round(Number(job.progress || 0) * 100)}%` : job.status === 'queued' ? 'Waiting' : 'Installing'
}

/** The pointer highlights what it moves over, not what scrolls under it. */
function hover(event: PointerEvent): void {
  if (event.pointerType !== 'mouse' || (!event.movementX && !event.movementY)) return
  const row = event.currentTarget as HTMLElement
  if (document.activeElement !== row) row.focus({ preventScroll: true })
}
</script>

<template>
  <section class="kiosk-shell bp-games" :data-platform="entry.keys[0]" :data-side="theme.layout.listSide">
    <!-- The banner is most of the screen; the platform's own picture is the rest. -->
    <div class="bp-games-art" aria-hidden="true">
      <img v-if="!backdrop && glow" class="bp-backdrop-glow" :src="glow" alt="">
      <img v-if="backdrop" class="bp-games-back" :src="backdrop" alt="">
      <img v-else-if="art" class="bp-games-console" :src="art" alt="">
      <div v-else-if="entry.platform" class="bp-games-console"><PlatformArt :platform="entry.platform" /></div>
    </div>
    <GameInfo v-if="game" :game="game" :videos="videos" :sound="sound" :video="theme.video" />
    <div class="bp-side-list">
      <header class="bp-games-head">
        <h1 class="kiosk-title">{{ entry.name }}</h1>
        <p v-if="facts" class="kiosk-sub">{{ facts }}</p>
        <button class="btn small ghost bp-back" type="button" tabindex="-1" @click="emit('back')">← All platforms</button>
      </header>
      <div v-if="tabs" class="bp-tabs" role="tablist" :aria-label="`${entry.name} games`">
        <kbd v-if="tabKeys[0]" class="keycap" aria-hidden="true">{{ tabKeys[0] }}</kbd>
        <button
          v-for="one in (['installed', 'missing'] as const)"
          :key="one"
          class="bp-tab"
          type="button"
          role="tab"
          :tabindex="one === tab ? 0 : -1"
          :aria-selected="one === tab"
          :data-tab="one"
          @click="emit('tab', one)"
        >{{ one === 'installed' ? 'Installed' : 'Not installed' }} <span class="c">{{ one === 'installed' ? entry.games.length : missingCount }}</span></button>
        <kbd v-if="tabKeys[1]" class="keycap" aria-hidden="true">{{ tabKeys[1] }}</kbd>
      </div>
      <div v-if="game" class="bp-list" role="group" :aria-label="`${entry.name} games`">
        <button
          v-for="rom in games"
          :key="rom.id"
          v-memo="[rom.id === game.id, rom.name, progress(rom), tab]"
          class="bp-game"
          :class="{ on: rom.id === game.id }"
          type="button"
          data-kiosk-item
          :data-current="rom.id === game.id ? '' : undefined"
          :aria-label="`${rom.installed ? 'Play' : jobs.has(rom.id) ? 'Installing' : 'Install'} ${rom.name}`"
          @focus="emit('select', rom.id)"
          @pointermove="hover"
          @click="emit('act', rom)"
          @contextmenu.prevent="emit('menu', rom)"
        >
          <span class="n">{{ rom.name }}</span>
          <span v-if="progress(rom)" class="p">{{ progress(rom) }}</span>
        </button>
      </div>
      <div v-else class="bp-list-empty">
        <p v-if="loading">Reading the shelf…</p>
        <template v-else-if="failed">
          <p>RomM didn't send this platform's games. The installed ones still work.</p>
          <button class="btn" type="button" data-kiosk-item @click="emit('retry')">Try again</button>
        </template>
        <p v-else-if="tab === 'missing'">Every game of this platform is installed.</p>
        <p v-else>Nothing from this platform is installed.</p>
      </div>
      <p v-if="game" class="bp-place" aria-hidden="true">{{ place }} / {{ games.length }}</p>
    </div>
  </section>
</template>
