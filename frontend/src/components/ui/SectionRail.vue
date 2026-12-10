<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, onUpdated, ref } from 'vue'
import AppIcon from './AppIcon.vue'

/**
 * A rail is a two-row shelf, not the whole category.  Rendering every card
 * turned "Recently added" into a copy of the All screen, so clip the track to
 * the first `rows` rows at the current column count and let See all carry the
 * rest.  The column count is read from the used grid template because the
 * cards are fluid: it changes with the window, not with a breakpoint list.
 */
const props = withDefaults(
  defineProps<{
    title: string
    count?: string | number
    allHref?: string
    rows?: number
    /** One line under the title: the rail's own caveat, not a page banner. */
    hint?: string
  }>(),
  { count: '', allHref: '', rows: 2, hint: '' },
)

const track = ref<HTMLElement | null>(null)
let timer = 0

function columns(el: HTMLElement): number {
  const template = getComputedStyle(el).gridTemplateColumns
  return template.split(/\s+/).filter((value) => value && value !== 'none').length || 1
}

function cap(): void {
  const el = track.value
  if (!el) return
  const limit = Math.max(1, props.rows) * columns(el)
  const children = Array.from(el.children) as HTMLElement[]
  children.forEach((child, index) => { child.hidden = index >= limit })
}

/** Coalesce a burst of resize events; a timeout also runs in a background tab. */
function schedule(): void {
  window.clearTimeout(timer)
  timer = window.setTimeout(cap, 120)
}

onMounted(() => {
  cap()
  window.addEventListener('resize', schedule)
})
onUpdated(() => { void nextTick(cap) })
onBeforeUnmount(() => {
  window.removeEventListener('resize', schedule)
  window.clearTimeout(timer)
})
</script>

<template>
  <section class="rail">
    <div class="rail-head">
      <h2>{{ title }}</h2>
      <span v-if="count !== ''" class="count">{{ count }}</span>
      <div class="more">
        <slot name="more" />
        <RouterLink v-if="allHref" class="btn small ghost" :to="allHref">
          <AppIcon name="grid" :size="15" /> See all
        </RouterLink>
      </div>
    </div>
    <p v-if="hint" class="rail-hint hint">{{ hint }}</p>
    <div ref="track" class="rail-track">
      <slot />
    </div>
  </section>
</template>
