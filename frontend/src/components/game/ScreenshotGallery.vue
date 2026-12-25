<script setup lang="ts">
import { computed } from 'vue'
import { useEventListener } from '@vueuse/core'
import Dialog from 'primevue/dialog'
import type { Shot } from '@/lib/screenshots'
import AppIcon from '../ui/AppIcon.vue'

/** The full-size viewer behind every screenshot tile; `index` is -1 while closed. */
const props = defineProps<{ shots: Shot[]; title: string; canDelete?: boolean }>()
const emit = defineEmits<{ remove: [id: number] }>()
const index = defineModel<number>('index', { required: true })

const open = computed({
  get: () => index.value >= 0,
  set: (value: boolean) => {
    if (!value) index.value = -1
  },
})
const current = computed<Shot | null>(() => props.shots[index.value] || null)

function step(delta: number): void {
  const count = props.shots.length
  if (count < 1) return
  index.value = (index.value + delta + count) % count
}

// Gallery keys while it is open, and only then: a left arrow on the page is
// still the browser's or the router's.
useEventListener(window, 'keydown', (event: KeyboardEvent) => {
  if (index.value < 0) return
  if (event.key === 'ArrowRight') {
    event.preventDefault()
    step(1)
  } else if (event.key === 'ArrowLeft') {
    event.preventDefault()
    step(-1)
  } else if (event.key === 'Escape') {
    index.value = -1
  }
})
</script>

<template>
  <!-- Screenshots open here, in a gallery: an <a target="_blank"> sends the
       desktop shell to the system browser, which leaves the app entirely. -->
  <Dialog
    v-model:visible="open"
    modal
    :header="`Screenshots · ${title}`"
    :style="{ width: 'min(1200px, calc(100vw - 24px))' }"
    :draggable="false"
  >
    <div v-if="current" class="shot-gallery">
      <div class="shot-gallery-stage">
        <button
          v-if="shots.length > 1"
          class="shot-nav prev"
          type="button"
          aria-label="Previous screenshot"
          @click="step(-1)"
        >
          <AppIcon name="prev" :size="20" />
        </button>
        <img class="shot-gallery-image" :src="current.url" :alt="current.label || 'Screenshot'">
        <button
          v-if="shots.length > 1"
          class="shot-nav next"
          type="button"
          aria-label="Next screenshot"
          @click="step(1)"
        >
          <AppIcon name="next" :size="20" />
        </button>
      </div>
      <div class="shot-gallery-bar">
        <span class="shot-gallery-count">{{ index + 1 }} / {{ shots.length }}</span>
        <span class="shot-gallery-name">{{ current.mine ? current.label : 'Scraped screenshot' }}</span>
        <span class="grow" />
        <button
          v-if="canDelete && current.mine"
          class="btn small danger"
          type="button"
          @click="emit('remove', current.id)"
        >
          <AppIcon name="trash" :size="13" /> Delete
        </button>
      </div>
    </div>
  </Dialog>
</template>

<style scoped>
.shot-gallery { display: grid; gap: 10px; }
.shot-gallery-stage { position: relative; display: flex; align-items: center; justify-content: center; min-height: 240px; padding: 6px; border: 1px solid var(--line-soft); border-radius: 12px; background: color-mix(in srgb, var(--bg) 60%, transparent); }
.shot-gallery-image { display: block; max-width: 100%; max-height: 70vh; object-fit: contain; border-radius: 8px; }
.shot-nav { position: absolute; top: 50%; display: grid; place-items: center; width: 40px; height: 40px; margin-top: -20px; border: 1px solid var(--line); border-radius: 8px; background: color-mix(in srgb, var(--bg) 82%, transparent); color: var(--text); cursor: pointer; }
.shot-nav:hover { border-color: color-mix(in srgb, var(--cyan) 50%, transparent); color: var(--accent, var(--cyan)); }
.shot-nav.prev { left: 10px; }
.shot-nav.next { right: 10px; }
.shot-gallery-bar { display: flex; align-items: center; gap: 10px; }
.shot-gallery-count { font-family: var(--mono); font-size: 11.5px; color: var(--muted-2); }
.shot-gallery-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--muted); font-size: 12.5px; }
</style>
