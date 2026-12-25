<script setup lang="ts">
/**
 * Big Picture (#267): the cabinet's ten-foot screen, as a mode of the main
 * app rather than a second bundle.
 *
 * The installed games are a wall of covers driven by the focus grid, with the
 * game under the ring told in full above it.  A controller or the arrow keys
 * alone can land on a game, start it, and open its menu.  Attract mode and the
 * PIN lock follow on #267.
 */
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { refDebounced } from '@vueuse/core'
import type { InstalledRom, Rom } from '@/api/types'
import { useStatusStore } from '@/composables/useStatus'
import { useInstallsQuery } from '@/composables/queries'
import { useFocusGrid } from '@/composables/useFocusGrid'
import { useGameMenu } from '@/composables/useGameMenu'
import { useRomActions } from '@/composables/useRomActions'
import { labelsForProfile } from '@/lib/controllerProfile'
import { openOverlay, padInOverlay } from '@/lib/overlayPad'
import BigPictureHero from '@/components/bigpicture/BigPictureHero.vue'
import Banner from '@/components/ui/Banner.vue'
import CoverImage from '@/components/ui/CoverImage.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import InputHint from '@/components/ui/InputHint.vue'

/** How long the ring rests on a game before RomM is asked about it. */
const DETAIL_DELAY_MS = 250

const router = useRouter()
const status = useStatusStore()
const actions = useRomActions()
const menu = useGameMenu()
const { installs, isPending, isError, error, refetch } = useInstallsQuery()

/** The shelf's own card shape, so CoverImage reads it the same way. */
function cardOf(entry: InstalledRom): Rom {
  return {
    id: entry.rom_id,
    name: entry.name,
    cover: entry.cover,
    size: entry.size,
    genres: entry.genres,
    platform_slug: entry.platform,
    platform_fs_slug: entry.platform,
    platform_name: entry.platform_name,
    installed: true,
  } as unknown as Rom
}

const games = computed<Rom[]>(() => [...installs.value]
  .sort((left, right) => left.name.localeCompare(right.name))
  .map(cardOf))

/** Loading is not empty, and a failed read is not an empty library. */
const view = computed<'games' | 'loading' | 'error' | 'empty'>(() => {
  if (games.value.length) return 'games'
  if (isPending.value) return 'loading'
  return isError.value ? 'error' : 'empty'
})

const focusedId = ref(0)
const detailId = refDebounced(focusedId, DETAIL_DELAY_MS)
const focused = computed<Rom | null>(() => games.value.find((rom) => rom.id === focusedId.value) ?? games.value[0] ?? null)

const starting = computed(() => games.value.some((rom) => actions.isBusy(rom.id)))
const failure = computed(() => {
  const failed = actions.playError.value
  return failed && Number(failed.romId) === Number(focused.value?.id) ? failed.message : ''
})
const update = computed(() => {
  const asked = actions.updatePrompt.value
  if (!asked || Number(asked.romId) !== Number(focused.value?.id)) return ''
  const { name, emulator, latest_version: latest } = asked.pending
  return `${String(name || emulator || 'The emulator')} can be updated${latest ? ` to ${String(latest)}` : ''}, so the game didn't start.`
})

const labels = computed(() => labelsForProfile(status.status.value?.controller?.profile || 'keyboard'))

function play(rom: Rom, allowOutdated = false): void {
  // One launch at a time: a second press while it starts is not a second game.
  if (starting.value) return
  actions.updatePrompt.value = null
  void actions.playRom(rom.id, { allowOutdated })
}

function openMenu(): void {
  const tile = grid.focusedTile()
  const rom = games.value.find((entry) => String(entry.id) === tile?.dataset.romId)
  if (tile && rom) menu.openFromButton(rom, tile)
}

function leave(): void {
  void router.push('/')
}

/**
 * What the tile announces: the game and its platform, both from the install
 * record, so the label is right the moment focus lands instead of trailing it
 * with the 250 ms detail read (#267).
 */
function tileLabel(rom: Rom): string {
  const platform = String(rom.platform_name || '').trim()
  return platform ? `${rom.name}, ${platform}` : rom.name
}

const grid = useFocusGrid({
  enabled: () => !openOverlay(),
  onBack: leave,
  onMenu: openMenu,
  onPadElsewhere: padInOverlay,
})

/** Keep the ring on something whenever the screen changes what it shows. */
function focusIfIdle(): void {
  if (!openOverlay() && !grid.focusedTile()) grid.focusFirst()
}

/** The button that was pressed goes away with the message it belonged to. */
function returnToGame(): void {
  void nextTick(() => {
    if (openOverlay() || grid.focusedTile()) return
    const tile = grid.tiles().find((entry) => entry.dataset.romId === String(focusedId.value))
    if (tile) tile.focus()
    else grid.focusFirst()
  })
}

onMounted(focusIfIdle)
watch([() => games.value.length, view], returnToGame, { flush: 'post' })
watch([failure, update], returnToGame, { flush: 'post' })
</script>

<template>
  <div class="bp" role="main" aria-label="Big Picture">
    <header class="bp-head">
      <div class="bp-title">
        <h1>Big Picture</h1>
        <span v-if="games.length" class="bp-count">{{ games.length }} installed</span>
      </div>
      <!-- Only what a press does right now. -->
      <div class="bp-hints">
        <InputHint v-if="view === 'games'" :input="labels.move" label="move" />
        <InputHint v-if="view === 'games'" :input="labels.accept" label="play" />
        <InputHint v-if="view === 'games'" :input="labels.start" label="menu" />
        <InputHint v-if="view === 'error'" :input="labels.accept" label="try again" />
        <InputHint v-if="view === 'empty'" :input="labels.accept" label="open the library" />
        <InputHint :input="labels.back" label="go back" />
      </div>
    </header>

    <template v-if="view === 'games' && focused">
      <BigPictureHero :game="focused" :detail-id="detailId" :busy="actions.isBusy(focused.id)" />
      <Banner v-if="failure" tone="bad" title="The game did not start" :text="failure" role="alert" />
      <Banner v-else-if="update" tone="warn" :text="`${update} To update it first, open the menu with ${labels.start}.`" role="alert">
        <template #action>
          <button class="btn small bp-action" type="button" data-focus-item @click="play(focused, true)">Play without updating</button>
        </template>
      </Banner>
      <div class="bp-grid">
        <button
          v-for="rom in games"
          :key="rom.id"
          type="button"
          class="bp-tile"
          data-focus-item
          :data-rom-id="rom.id"
          :aria-label="tileLabel(rom)"
          @focus="focusedId = rom.id"
          @click="play(rom)"
          @contextmenu.prevent="menu.openFromPointer(rom, $event)"
        >
          <CoverImage :rom="rom" size="large" loading="eager" />
          <span class="bp-name">{{ rom.name }}</span>
        </button>
      </div>
    </template>
    <p v-else-if="view === 'loading'" class="bp-note" role="status"><span class="spinner" /> Reading your installed games…</p>
    <div v-else class="bp-note">
      <EmptyState
        v-if="view === 'error'"
        glyph="alert"
        tone="bad"
        title="Your installed games didn't load"
        body="RomMArcade couldn't read the list, so there's nothing to show here. Your games are still on this machine. Try again, or go back to the library."
        :detail="error instanceof Error ? error.message : ''"
      >
        <button class="btn primary bp-action" type="button" data-focus-item @click="refetch()">Try again</button>
      </EmptyState>
      <EmptyState
        v-else
        title="No games installed yet"
        body="Big Picture shows the games on this machine. Install one from the library, and it appears here."
      >
        <button class="btn primary bp-action" type="button" data-focus-item @click="leave">Open the library</button>
      </EmptyState>
    </div>
  </div>
</template>

<style scoped>
.bp {
  position: fixed;
  inset: 0;
  z-index: 40;
  display: flex;
  flex-direction: column;
  gap: 18px;
  padding: 28px 40px 20px;
  background: var(--bg);
  color: var(--text);
  overflow: hidden;
}
.bp-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px 16px;
}
.bp-title {
  display: flex;
  align-items: baseline;
  gap: 14px;
}
.bp-head h1 {
  margin: 0;
  font-size: 28px;
  font-weight: 800;
  letter-spacing: -.02em;
}
.bp-count {
  color: var(--muted);
  font-size: 15px;
}
.bp-grid {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(170px, 1fr));
  gap: 22px 18px;
  align-content: start;
  overflow-y: auto;
  /* Room for the ring and its glow, which the scroller would cut off. */
  margin: -6px -14px 0;
  padding: 14px 14px 40px;
}
.bp-tile {
  display: grid;
  gap: 8px;
  padding: 0;
  border: 0;
  background: none;
  text-align: left;
  cursor: pointer;
  border-radius: var(--radius);
}
.bp-tile :deep(.cover) {
  position: relative;
  aspect-ratio: 3 / 4;
  width: 100%;
  border-radius: var(--radius);
  overflow: hidden;
  background: var(--panel);
  border: 1px solid var(--line);
}
.bp-tile :deep(.cover img) {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
/* A thin light edge keeps dark art from running into the page; the game you are
   on gets a solid ring, a glow in the accent and a shadow that lifts it. */
.bp-tile :deep(.cover) {
  border-color: color-mix(in srgb, var(--text) 12%, transparent);
  box-shadow: 0 18px 34px -16px rgba(0, 0, 0, .65);
  transition: transform .2s ease, box-shadow .2s ease;
}
.bp-tile:focus {
  outline: none;
}
.bp-tile:focus :deep(.cover) {
  border-color: transparent;
  box-shadow: 0 0 0 4px var(--text), 0 18px 44px rgba(0, 0, 0, .5), 0 0 34px color-mix(in srgb, var(--cyan) 42%, transparent);
  transform: scale(1.02);
}
@media (prefers-reduced-motion: reduce) {
  .bp-tile :deep(.cover) { transition: none; }
  .bp-tile:focus :deep(.cover) { transform: none; }
}
.bp-tile:focus .bp-name {
  color: var(--cyan);
}
.bp-name {
  font-size: 15px;
  font-weight: 650;
  line-height: 1.25;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.bp-note {
  flex: 1;
  margin: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  color: var(--muted);
  font-size: 18px;
}
.bp-action:focus {
  outline: 3px solid var(--cyan);
  outline-offset: 4px;
}
.bp-hints {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 20px;
  align-items: center;
  padding: 8px 18px 8px 10px;
  border: 1px solid color-mix(in srgb, var(--text) 14%, transparent);
  border-radius: 999px;
  background: color-mix(in srgb, var(--panel) 80%, transparent);
  color: var(--text);
  font-size: 15px;
}
.bp-hints :deep(.input-hint) { gap: 7px; }
</style>
