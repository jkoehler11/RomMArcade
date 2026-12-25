<script setup lang="ts">
/**
 * One platform's games: the list on one side, the highlighted game on the other.
 */
import { computed } from 'vue'
import type { Rom } from '@/api/types'
import { plural } from '@/lib/format'
import GameInfo from './GameInfo.vue'
import type { ShelfEntry } from './shelf'
import type { Theme } from './theme'

const props = defineProps<{ entry: ShelfEntry; selected: number; theme: Theme; loading: boolean }>()
const emit = defineEmits<{ select: [id: number]; play: [rom: Rom]; back: [] }>()

const game = computed(() => props.entry.games.find((rom) => rom.id === props.selected) ?? props.entry.games[0])
const place = computed(() => props.entry.games.findIndex((rom) => rom.id === game.value?.id) + 1)
const facts = computed(() => [props.entry.released.slice(0, 4), plural(props.entry.count, 'game')].filter(Boolean).join(' · '))

/** The pointer highlights what it moves over, not what scrolls under it. */
function hover(event: PointerEvent): void {
  if (event.pointerType !== 'mouse' || (!event.movementX && !event.movementY)) return
  const row = event.currentTarget as HTMLElement
  if (document.activeElement !== row) row.focus({ preventScroll: true })
}
</script>

<template>
  <section class="kiosk-shell bp-games" :data-platform="entry.keys[0]" :data-side="theme.layout.listSide">
    <header class="bp-games-head">
      <button class="btn small ghost bp-back" type="button" tabindex="-1" @click="emit('back')">← All platforms</button>
      <h1 class="kiosk-title">{{ entry.name }}</h1>
      <p class="kiosk-sub">{{ facts }}</p>
    </header>
    <div v-if="game" class="bp-games-body">
      <div class="bp-list" role="group" :aria-label="`${entry.name} games`">
        <button
          v-for="rom in entry.games"
          :key="rom.id"
          class="bp-game"
          :class="{ on: rom.id === game.id }"
          type="button"
          data-kiosk-item
          :data-current="rom.id === game.id ? '' : undefined"
          :aria-label="`Play ${rom.name}`"
          @focus="emit('select', rom.id)"
          @pointermove="hover"
          @click="emit('play', rom)"
        >
          <span class="n">{{ rom.name }}</span>
          <span v-if="entry.kind !== 'platform'" class="p">{{ rom.platform_name || rom.platform_fs_slug }}</span>
        </button>
      </div>
      <GameInfo :game="game" />
      <p class="bp-place" aria-hidden="true">{{ place }} / {{ entry.games.length }}</p>
    </div>
    <div v-else class="kiosk-empty">
      <p v-if="loading">Reading the shelf…</p>
      <template v-else>
        <h2>Nothing from this platform is installed.</h2>
        <p>Pick another platform, or let an operator install a game from the library.</p>
      </template>
    </div>
  </section>
</template>
