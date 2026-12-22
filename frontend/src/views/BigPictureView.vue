<script setup lang="ts">
/**
 * Big Picture (#267): the cabinet's ten-foot screen, as a mode of the main
 * app rather than a second bundle.
 *
 * Slice 2: the hero band and the detail line follow the focused tile (focus
 * change, not activation), and the wall has its four states (loading, error
 * with retry, empty, populated).  Still to come on #267: playing from here,
 * the Start action menu, attract mode and the kiosk lock wiring.
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import type { HistoryEntry, InstalledRom, Rom } from '@/api/types'
import { useStatusStore } from '@/composables/useStatus'
import { useInstallsQuery, usePlatformsQuery } from '@/composables/queries'
import { useFocusGrid } from '@/composables/useFocusGrid'
import { labelsForProfile } from '@/lib/controllerProfile'
import { fmtBytes, fmtPlaytime, timeAgo } from '@/lib/format'
import CoverImage from '@/components/ui/CoverImage.vue'
import InputHint from '@/components/ui/InputHint.vue'

const router = useRouter()
const status = useStatusStore()
const { installs, history, isPending, isError, isFetching, refetch } = useInstallsQuery()
const { platforms } = usePlatformsQuery()

/** The shelf's own card shape, so CoverImage reads it the same way. */
function cardOf(entry: InstalledRom): Rom {
  return {
    id: entry.rom_id,
    name: entry.name,
    cover: entry.cover,
    size: entry.size,
    platform_slug: entry.platform,
    platform_fs_slug: entry.platform,
    installed: true,
  } as unknown as Rom
}

const entries = computed<InstalledRom[]>(() =>
  [...installs.value].sort((left, right) => left.name.localeCompare(right.name)))
const games = computed<Rom[]>(() => entries.value.map(cardOf))

const labels = computed(() => labelsForProfile(status.status.value?.controller?.profile || 'keyboard'))

function open(rom: Rom): void {
  void router.push(`/game/${rom.id}`)
}

const grid = useFocusGrid({
  onBack: () => void router.push('/'),
})

/** Keep the ring on a tile whenever the wall fills in or reloads. */
function focusIfIdle(): void {
  if (!grid.focusedTile()) grid.focusFirst()
}

onMounted(focusIfIdle)
watch(() => games.value.length, focusIfIdle, { flush: 'post' })

// ------------------------------------------------------------- readout ---
type WallState = 'loading' | 'error' | 'empty' | 'ready'

const state = computed<WallState>(() => {
  if (isPending.value) return 'loading'
  if (isError.value) return 'error'
  if (!games.value.length) return 'empty'
  return 'ready'
})

const focusedId = computed(() => {
  const id = Number(grid.focused.value?.dataset.romId)
  return Number.isFinite(id) && id > 0 ? id : 0
})

const byId = computed(() => new Map(installs.value.map((entry) => [entry.rom_id, entry])))

/** The focused game, or the first tile before focus lands. */
const focused = computed<InstalledRom | null>(() =>
  byId.value.get(focusedId.value) ?? entries.value[0] ?? null)

/** Newest row per game: the payload returns history newest first. */
const historyById = computed(() => {
  const map = new Map<number, HistoryEntry>()
  for (const entry of history.value) {
    if (!map.has(entry.rom_id)) map.set(entry.rom_id, entry)
  }
  return map
})

const platformNames = computed(() => {
  const map = new Map<string, string>()
  for (const platform of platforms.value) {
    const name = platform.display_name || platform.name
    if (!name) continue
    map.set(platform.slug, name)
    if (platform.fs_slug) map.set(platform.fs_slug, name)
  }
  return map
})

const heroMeta = computed(() => {
  const entry = focused.value
  if (!entry) return ''
  const parts: string[] = []
  const platform = platformNames.value.get(entry.platform) || entry.platform
  if (platform) parts.push(platform)
  const genres = Array.isArray(entry.genres)
    ? entry.genres.filter((genre): genre is string => typeof genre === 'string' && genre.trim() !== '')
    : []
  if (genres.length) {
    const shown = genres.slice(0, 3).join(', ')
    parts.push(genres.length > 3 ? `${shown} +${genres.length - 3}` : shown)
  }
  if (typeof entry.size === 'number' && entry.size > 0) parts.push(fmtBytes(entry.size))
  return parts.join(' · ')
})

/** Art only for a real cover path: `cover: true` is a flag, not an image. */
const artFailed = ref(false)
watch(() => focused.value?.rom_id, () => { artFailed.value = false })
const heroArt = computed(() => {
  const entry = focused.value
  if (state.value !== 'ready' || !entry || artFailed.value) return false
  return typeof entry.cover === 'string' && entry.cover.trim() !== ''
})

function monthYear(iso: string | undefined): string {
  if (!iso) return ''
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleDateString(undefined, { month: 'short', year: 'numeric' })
}

const detailLine = computed(() => {
  const entry = focused.value
  if (state.value !== 'ready' || !entry) return ''
  const parts: string[] = []
  const played = historyById.value.get(entry.rom_id)
  const when = played ? timeAgo(played.played_at) : ''
  if (played && when) {
    parts.push(`Last played ${when}`)
    const total = Number(played.playtime) || 0
    if (total > 0) parts.push(total < 60 ? '<1 min' : fmtPlaytime(total))
  } else {
    parts.push('Not played yet')
  }
  const installed = monthYear(entry.installed_at)
  if (installed) parts.push(`Installed ${installed}`)
  return parts.join(' · ')
})
</script>

<template>
  <div class="bp" role="main" aria-label="Big Picture">
    <header class="bp-head">
      <h1>Big Picture</h1>
      <span v-if="state === 'ready'" class="bp-count">{{ games.length }} installed</span>
    </header>

    <template v-if="state === 'ready'">
      <section v-if="focused" class="bp-hero" aria-label="Focused game">
        <Transition name="bp-fade">
          <img
            v-if="heroArt"
            :key="focused.rom_id"
            class="bp-hero-art"
            :src="`/api/cover/${focused.rom_id}?size=large`"
            alt=""
            decoding="async"
            @error="artFailed = true"
          >
        </Transition>
        <div v-if="heroArt" class="bp-hero-scrim" aria-hidden="true" />
        <div class="bp-hero-text">
          <h2 class="bp-hero-name">{{ focused.name }}</h2>
          <p v-if="heroMeta" class="bp-hero-meta">{{ heroMeta }}</p>
        </div>
      </section>

      <div class="bp-grid">
        <button
          v-for="rom in games"
          :key="rom.id"
          type="button"
          class="bp-tile"
          data-focus-item
          :data-rom-id="rom.id"
          :aria-label="rom.name"
          :aria-describedby="detailLine ? 'bp-detail' : undefined"
          @click="open(rom)"
        >
          <CoverImage :rom="rom" size="large" loading="eager" />
          <span class="bp-name">{{ rom.name }}</span>
        </button>
      </div>

      <div class="bp-facts">
        <div v-if="focused" class="bp-compact">
          <span class="bp-compact-name">{{ focused.name }}</span>
          <span v-if="heroMeta" class="bp-compact-meta">{{ heroMeta }}</span>
        </div>
        <p v-if="detailLine" id="bp-detail" class="bp-detail">{{ detailLine }}</p>
      </div>
    </template>
    <p v-else-if="state === 'loading'" class="bp-empty" role="status">Reading installed games…</p>
    <div v-else-if="state === 'error'" class="bp-empty bp-error" role="alert">
      <span>Couldn't read installed games.</span>
      <button type="button" class="bp-retry" :disabled="isFetching" @click="refetch()">Try again</button>
    </div>
    <p v-else class="bp-empty">No games installed yet. Go back to the library to install one.</p>

    <footer class="bp-hints">
      <template v-if="state === 'ready'">
        <InputHint :input="labels.move" label="move" />
        <InputHint :input="labels.accept" label="open" />
      </template>
      <InputHint v-if="state !== 'loading'" :input="labels.back" label="go back" />
    </footer>
  </div>
</template>

<style scoped>
.bp {
  position: fixed;
  inset: 0;
  z-index: 40;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 28px 40px 20px;
  background: var(--bg);
  color: var(--text);
  overflow: hidden;
}
.bp-head {
  flex: none;
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 16px;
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
.bp-hero {
  position: relative;
  flex: none;
  height: clamp(140px, 24vh, 240px);
  border-radius: var(--radius);
  border: 1px solid var(--line);
  overflow: hidden;
  background: var(--panel);
}
.bp-hero-art {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  object-position: center 20%;
  display: block;
}
.bp-fade-enter-active,
.bp-fade-leave-active {
  transition: opacity 140ms ease;
}
.bp-fade-enter-from,
.bp-fade-leave-to {
  opacity: 0;
}
.bp-hero-scrim {
  position: absolute;
  inset: 0;
  pointer-events: none;
  background: linear-gradient(
    180deg,
    transparent 35%,
    color-mix(in srgb, var(--bg) 92%, transparent) 100%
  );
}
.bp-hero-text {
  position: absolute;
  left: 24px;
  right: 24px;
  bottom: 20px;
  display: grid;
  gap: 6px;
  z-index: 1;
}
.bp-hero-name {
  margin: 0;
  font-size: clamp(26px, 2.4vw, 40px);
  font-weight: 800;
  line-height: 1.08;
  text-wrap: balance;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.bp-hero-meta {
  margin: 0;
  font-size: 16px;
  color: var(--text);
  opacity: .88;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.bp-grid {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(170px, 1fr));
  gap: 22px 18px;
  align-content: start;
  overflow-y: auto;
  padding: 6px;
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
.bp-tile:focus {
  outline: none;
}
.bp-tile:focus-visible,
.bp-tile:focus {
  outline: 3px solid var(--cyan);
  outline-offset: 4px;
}
.bp-tile:focus .bp-name {
  color: var(--cyan);
}
.bp-name {
  font-size: 15px;
  font-weight: 650;
  line-height: 1.25;
  min-height: 2.5em;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.bp-facts {
  flex: none;
  min-height: 24px;
  display: grid;
  gap: 2px;
}
.bp-compact {
  display: none;
}
.bp-detail {
  margin: 0;
  min-height: 24px;
  color: var(--muted);
  font-size: 15px;
  line-height: 1.4;
}
.bp-empty {
  flex: 1;
  min-height: 0;
  margin: 0;
  display: grid;
  place-content: center;
  justify-items: center;
  gap: 14px;
  text-align: center;
  color: var(--muted);
  font-size: 18px;
}
.bp-retry {
  min-height: 44px;
  padding: 0 20px;
  border: 1px solid var(--line-strong, var(--line));
  border-radius: 10px;
  background: var(--panel-2);
  color: var(--text);
  font: inherit;
  font-size: 15px;
  font-weight: 650;
  cursor: pointer;
}
.bp-retry:disabled {
  opacity: .6;
  cursor: default;
}
.bp-retry:focus-visible,
.bp-retry:focus {
  outline: 3px solid var(--cyan);
  outline-offset: 3px;
}
.bp-hints {
  flex: none;
  min-height: 24px;
  display: flex;
  gap: 18px;
  align-items: center;
  color: var(--muted);
  font-size: 13px;
}
@media (prefers-reduced-motion: reduce) {
  .bp-fade-enter-active,
  .bp-fade-leave-active {
    transition: none;
  }
}
/* Mid sizes: the hero drops to a slim title strip with no art. */
@media (max-width: 1279px), (max-height: 719px) {
  .bp-hero {
    height: auto;
    min-height: 0;
    background: var(--panel);
  }
  .bp-hero-art,
  .bp-hero-scrim {
    display: none;
  }
  .bp-hero-text {
    position: static;
    padding: 12px 20px;
  }
  .bp-hero-name {
    font-size: 26px;
    -webkit-line-clamp: 1;
  }
  .bp-detail {
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
}
/* Narrow or short: no hero; the name and meta move into the detail band so
   the rail keeps at least two rows. */
@media (max-width: 999px), (max-height: 639px) {
  .bp-hero {
    display: none;
  }
  .bp-compact {
    display: grid;
    gap: 2px;
    min-width: 0;
  }
  .bp-compact-name {
    font-size: 20px;
    font-weight: 750;
    line-height: 1.2;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .bp-compact-meta {
    font-size: 14px;
    color: var(--text);
    opacity: .85;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
}
</style>
