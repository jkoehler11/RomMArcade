<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { usePinnedGames } from '@/composables/usePinnedGames'
import AppIcon from '@/components/ui/AppIcon.vue'

/**
 * The Pinned section of the sidebar: the games the person pinned from a card
 * or a game page, newest at the bottom under the main nav.  It renders nothing
 * when the list is empty, so a fresh profile shows no empty heading.
 */
const route = useRoute()
const pins = usePinnedGames()
const pinned = computed(() => pins.pinned.value)

function isCurrent(id: number): boolean {
  return route.name === 'game' && Number(route.params.id) === Number(id)
}

function coverUrl(id: number): string {
  return `/api/cover/${id}?size=small`
}
</script>

<template>
  <nav v-if="pinned.length" class="side-pinned" aria-label="Pinned games">
    <p class="side-pinned-title"><AppIcon name="pin" :size="11" /> Pinned</p>
    <div class="side-pinned-list">
      <div
        v-for="game in pinned"
        :key="game.id"
        class="side-pin"
        :class="{ active: isCurrent(game.id) }"
      >
        <RouterLink
          class="side-pin-link"
          :to="`/game/${game.id}`"
          :title="game.name"
          :aria-current="isCurrent(game.id) ? 'page' : undefined"
        >
          <span class="side-pin-cover" aria-hidden="true">
            <img v-if="game.cover" :src="coverUrl(game.id)" alt="" loading="lazy" decoding="async">
            <AppIcon v-else name="cart" :size="12" />
          </span>
          <span class="side-pin-name">{{ game.name }}</span>
        </RouterLink>
        <button
          class="side-pin-unpin"
          type="button"
          :aria-label="`Unpin ${game.name}`"
          :title="`Unpin ${game.name}`"
          @click="pins.unpin(game.id)"
        >
          <AppIcon name="close" :size="12" />
        </button>
      </div>
    </div>
  </nav>
</template>

<style scoped>
/* The pinned list is the one part of the static sidebar that scrolls: it
   takes the free height between the nav and the footer, keeps its heading in
   place and scrolls its own rows when there are more than fit. */
.side-pinned {
  display: flex; flex-direction: column; flex: 1 1000 auto; min-height: 92px;
  min-width: 0; margin-top: .45rem; margin-bottom: .2rem;
}
.side-pinned-title {
  flex: none; display: flex; align-items: center; gap: .4rem;
  margin: .35rem .75rem .45rem;
  font-family: var(--mono, ui-monospace, monospace); font-size: 11px;
  letter-spacing: .12em; text-transform: uppercase; color: var(--muted-2);
}
.side-pinned-list {
  display: flex; flex-direction: column; gap: .2rem;
  min-height: 0; overflow-y: auto; overscroll-behavior: contain;
  scrollbar-width: thin; padding-bottom: .35rem;
  /* Out to the sidebar's edge: WebKitGTK draws the scrollbar over the rows,
     and widened under the pointer it covered the unpin buttons. */
  margin-right: -1rem; padding-right: 1rem;
}
.side-pin { display: flex; align-items: center; gap: .15rem; min-width: 0; border-radius: 8px; }
.side-pin-link {
  flex: 1 1 auto; min-width: 0; display: flex; align-items: center; gap: .6rem;
  padding: .35rem .75rem; border-radius: 8px; text-decoration: none;
  color: var(--muted); font-size: .8125rem; font-weight: 600;
  transition: color .15s, background .15s;
}
.side-pin-cover {
  flex: none; width: 24px; height: 32px; display: grid; place-items: center;
  border-radius: 4px; overflow: hidden; border: 1px solid var(--line);
  background: var(--panel-2); color: var(--muted-2);
}
.side-pin-cover img { width: 100%; height: 100%; object-fit: cover; display: block; }
.side-pin-name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.side-pin-link:hover { color: var(--text); background: color-mix(in srgb, var(--text) 5%, transparent); }
.side-pin.active .side-pin-link { color: var(--cyan); background: color-mix(in srgb, var(--cyan) 12%, transparent); }
.side-pin-unpin {
  flex: none; width: 24px; height: 24px; display: grid; place-items: center;
  margin-right: .5rem; border: 0; border-radius: 6px; background: transparent;
  color: var(--muted-2); cursor: pointer; opacity: 0;
  transition: opacity .15s, color .15s, background .15s;
}
.side-pin:hover .side-pin-unpin, .side-pin:focus-within .side-pin-unpin, .side-pin-unpin:focus-visible { opacity: 1; }
.side-pin-unpin:hover { color: var(--text); background: color-mix(in srgb, var(--text) 6%, transparent); }
</style>
