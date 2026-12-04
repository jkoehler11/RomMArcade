<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { Platform } from '@/api/types'
import { plural } from '@/lib/format'
import AppIcon from '@/components/ui/AppIcon.vue'
import PlatformCard from '@/components/ui/PlatformCard.vue'

/**
 * One company's shelf: a single row of platform cards that scrolls sideways
 * instead of wrapping, with arrows for the overflow.  The arrows only exist
 * when the row overflows, so a company with two systems keeps a plain row.
 */
const props = defineProps<{ name: string; platforms: Platform[]; games: number }>()

const track = ref<HTMLElement | null>(null)
const scrollable = ref(false)
const atStart = ref(true)
const atEnd = ref(false)
let observer: ResizeObserver | null = null

function measure(): void {
  const el = track.value
  if (!el) return
  scrollable.value = el.scrollWidth - el.clientWidth > 4
  atStart.value = el.scrollLeft <= 2
  atEnd.value = el.scrollLeft + el.clientWidth >= el.scrollWidth - 2
}

function nudge(direction: -1 | 1): void {
  const el = track.value
  if (!el) return
  el.scrollBy({ left: direction * Math.max(240, Math.round(el.clientWidth * 0.8)), behavior: 'smooth' })
}

onMounted(() => {
  void nextTick(measure)
  if (typeof ResizeObserver !== 'undefined' && track.value) {
    observer = new ResizeObserver(() => measure())
    observer.observe(track.value)
  }
  window.addEventListener('resize', measure)
})

onBeforeUnmount(() => {
  observer?.disconnect()
  window.removeEventListener('resize', measure)
})

watch(() => props.platforms, () => { void nextTick(measure) })
</script>

<template>
  <section class="company-block">
    <div class="company-head">
      <h2>{{ name }}</h2>
      <span class="count">{{ plural(platforms.length, 'system') }}</span>
      <span class="company-games">{{ plural(games, 'game') }}</span>
      <div v-if="scrollable" class="company-arrows">
        <button
          type="button"
          :disabled="atStart"
          :aria-label="`Scroll ${name} left`"
          @click="nudge(-1)"
        >
          <AppIcon name="prev" :size="14" />
        </button>
        <button
          type="button"
          :disabled="atEnd"
          :aria-label="`Scroll ${name} right`"
          @click="nudge(1)"
        >
          <AppIcon name="next" :size="14" />
        </button>
      </div>
    </div>
    <div ref="track" class="company-track" @scroll.passive="measure">
      <PlatformCard v-for="platform in platforms" :key="platform.id" :platform="platform" />
    </div>
  </section>
</template>
