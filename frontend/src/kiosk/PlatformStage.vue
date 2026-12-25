<script setup lang="ts">
/**
 * The platforms, one at a time and oldest first.  Left and right walk them; the
 * years along the bottom are the same walk, so a person sees where they are.
 *
 * Only the platform in the middle is a control for the ring.  The arrows and
 * the years are for a mouse or a finger, and stay out of the tab order.
 */
import { computed, ref, watch } from 'vue'
import AppIcon from '@/components/ui/AppIcon.vue'
import CoverImage from '@/components/ui/CoverImage.vue'
import PlatformArt from '@/components/ui/PlatformArt.vue'
import { plural } from '@/lib/format'
import type { ShelfEntry } from './shelf'
import { imageUrl, type Theme } from './theme'

const props = defineProps<{ shelf: ShelfEntry[]; index: number; theme: Theme }>()
const emit = defineEmits<{ open: []; menu: []; step: [by: number]; pick: [index: number] }>()

const COVERS = 7

const current = computed(() => props.shelf[props.index] as ShelfEntry)
const facts = computed(() => [
  current.value.released.slice(0, 4),
  current.value.maker,
  plural(current.value.count, 'game'),
].filter(Boolean))
const spoken = computed(() => `${current.value.name}, ${facts.value.join(', ')}. ${props.index + 1} of ${props.shelf.length}.`)

/**
 * Who stands where: 0 in the middle, 1 on its right.  Two more on each side are
 * there unseen, so that a step slides them in instead of making them appear.
 */
const standing = computed(() => {
  const count = props.shelf.length
  const reach = props.theme.layout.neighbors ? 2 : 0
  return props.shelf.flatMap((entry, at) => {
    let place = at - props.index
    if (place > count / 2) place -= count
    if (place <= -count / 2) place += count
    return Math.abs(place) <= reach ? [{ entry, place }] : []
  })
})

const art = (entry: ShelfEntry): string => imageUrl(props.theme, 'platform', entry.keys)
const logo = computed(() => imageUrl(props.theme, 'platformLogo', current.value.keys))
const backdrop = computed(() => imageUrl(props.theme, 'platformBackground', current.value.keys))
/** The console's own colours, spread over the screen behind it. */
const glow = computed(() => {
  const platform = current.value.platform
  const key = platform?.slug || platform?.fs_slug
  if (!key || current.value.color) return ''
  const alt = platform.fs_slug && platform.fs_slug !== key ? `?alt=${encodeURIComponent(platform.fs_slug)}` : ''
  return `/api/platform-icon/${encodeURIComponent(key)}${alt}`
})
const covers = computed(() => (props.theme.layout.covers
  ? current.value.games.filter((game) => game.cover).slice(0, COVERS)
  : []))

const button = ref<HTMLButtonElement | null>(null)
/** A click on an arrow takes the ring; OK should still open the platform. */
watch(() => props.index, () => {
  if (document.activeElement?.closest('.bp-side')) button.value?.focus({ preventScroll: true })
}, { flush: 'post' })
</script>

<template>
  <section
    class="kiosk-shell bp-stage"
    :data-platform="current.keys[0]"
    :style="current.color ? { '--platform-color': current.color } : undefined"
  >
    <Transition name="bp-fade">
      <div :key="current.key" class="bp-backdrop" aria-hidden="true">
        <img v-if="backdrop" class="bp-backdrop-art" :src="backdrop" alt="">
        <img v-else-if="glow" class="bp-backdrop-glow" :src="glow" alt="">
      </div>
    </Transition>

    <div class="bp-consoles">
      <button
        v-if="shelf.length > 1"
        class="bp-side left"
        type="button"
        tabindex="-1"
        aria-label="Previous platform"
        @click="emit('step', -1)"
      ><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M15 4 7 12l8 8" /></svg></button>
      <button
        ref="button"
        class="bp-platform"
        type="button"
        data-kiosk-item
        :aria-label="`Open ${current.name}, ${plural(current.count, 'game')}`"
        @click="emit('open')"
        @contextmenu.prevent="emit('menu')"
      >
        <span
          v-for="{ entry, place } in standing"
          :key="entry.key"
          class="bp-console"
          :data-place="place"
          :aria-hidden="place !== 0"
        >
          <img v-if="art(entry)" class="bp-console-art" :src="art(entry)" alt="">
          <PlatformArt v-else-if="entry.platform" :platform="entry.platform" />
          <AppIcon v-else class="bp-console-icon" :name="entry.kind === 'recent' ? 'clock' : 'grid'" />
        </span>
      </button>
      <button
        v-if="shelf.length > 1"
        class="bp-side right"
        type="button"
        tabindex="-1"
        aria-label="Next platform"
        @click="emit('step', 1)"
      ><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m9 4 8 8-8 8" /></svg></button>
    </div>

    <div class="bp-caption">
      <h1 class="kiosk-title" :class="{ 'has-logo': logo }">
        <img v-if="logo" class="bp-logo" :src="logo" :alt="current.name">
        <template v-else>{{ current.name }}</template>
      </h1>
      <p class="kiosk-sub">
        <template v-for="(fact, at) in facts" :key="at"><span v-if="at" class="bp-dot" aria-hidden="true"> · </span><span>{{ fact }}</span></template>
      </p>
      <div v-if="covers.length" class="bp-covers" aria-hidden="true">
        <CoverImage v-for="game in covers" :key="game.id" :rom="game" size="small" loading="eager" />
      </div>
    </div>

    <div v-if="theme.layout.timeline && shelf.length > 1" class="bp-years" aria-hidden="true">
      <div class="bp-years-row" :style="{ '--at': index }">
        <button
          v-for="(entry, at) in shelf"
          :key="entry.key"
          class="bp-year"
          :class="{ on: at === index }"
          type="button"
          tabindex="-1"
          @click="emit('pick', at)"
        >
          <i />
          <span>{{ entry.kind === 'recent' ? 'Recent' : entry.kind === 'all' ? 'All' : entry.released.slice(0, 4) }}</span>
        </button>
      </div>
    </div>
    <p class="sr-only" role="status">{{ spoken }}</p>
  </section>
</template>
