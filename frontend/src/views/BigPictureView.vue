<script setup lang="ts">
/**
 * Big Picture (#267): the cabinet's ten-foot screen, as a mode of the main
 * app rather than a second bundle.
 *
 * First slice: the installed games as a wall of covers driven by the focus
 * grid, so a controller or the arrow keys alone can land on a game and open
 * it.  The hero row, the detail panel, playing from here, the action menu and
 * attract mode follow on #267.
 */
import { computed, onMounted, watch } from 'vue'
import { useRouter } from 'vue-router'
import type { InstalledRom, Rom } from '@/api/types'
import { useStatusStore } from '@/composables/useStatus'
import { useInstallsQuery } from '@/composables/queries'
import { useFocusGrid } from '@/composables/useFocusGrid'
import { labelsForProfile } from '@/lib/controllerProfile'
import CoverImage from '@/components/ui/CoverImage.vue'
import InputHint from '@/components/ui/InputHint.vue'

const router = useRouter()
const status = useStatusStore()
const { installs } = useInstallsQuery()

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

const games = computed<Rom[]>(() => [...installs.value]
  .sort((left, right) => left.name.localeCompare(right.name))
  .map(cardOf))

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
</script>

<template>
  <div class="bp" role="main" aria-label="Big Picture">
    <header class="bp-head">
      <h1>Big Picture</h1>
      <span v-if="games.length" class="bp-count">{{ games.length }} installed</span>
    </header>

    <div v-if="games.length" class="bp-grid">
      <button
        v-for="rom in games"
        :key="rom.id"
        type="button"
        class="bp-tile"
        data-focus-item
        :data-rom-id="rom.id"
        :aria-label="rom.name"
        @click="open(rom)"
      >
        <CoverImage :rom="rom" size="large" loading="eager" />
        <span class="bp-name">{{ rom.name }}</span>
      </button>
    </div>
    <p v-else class="bp-empty">No games installed yet. Install one from the library.</p>

    <footer class="bp-hints">
      <InputHint :input="labels.move" label="move" />
      <InputHint :input="labels.accept" label="open" />
      <InputHint :input="labels.back" label="go back" />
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
  gap: 18px;
  padding: 28px 40px 20px;
  background: var(--bg);
  color: var(--text);
  overflow: hidden;
}
.bp-head {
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
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.bp-empty {
  flex: 1;
  margin: 0;
  display: grid;
  place-items: center;
  color: var(--muted);
  font-size: 18px;
}
.bp-hints {
  display: flex;
  gap: 18px;
  align-items: center;
  color: var(--muted);
  font-size: 13px;
}
</style>
