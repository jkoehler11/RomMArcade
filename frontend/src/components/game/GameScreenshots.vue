<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { RomDetail } from '@/api/types'
import { shotsOf } from '@/lib/screenshots'
import AppIcon from '../ui/AppIcon.vue'
import ScreenshotGallery from './ScreenshotGallery.vue'

/**
 * The Overview's screenshots: look, and open one full size.  Adding and
 * deleting stay in the Media tab, which reads the same query.
 */
const props = defineProps<{ rom: RomDetail }>()

/** Two rows on a desktop; the rest are one click away in the Media tab. */
const LIMIT = 8

const mediaQuery = useQuery({
  queryKey: computed(() => keys.romMedia(props.rom.id)),
  queryFn: () => api.romMedia(props.rom.id),
  staleTime: 30_000,
})

// A file RomM lists but no longer has is left out, not drawn as a broken image.
const broken = reactive(new Set<string>())
const index = ref(-1)
watch(() => props.rom.id, () => {
  broken.clear()
  index.value = -1
})
const shots = computed(() => shotsOf(mediaQuery.data.value?.media?.screenshots).filter((shot) => !broken.has(shot.key)))
</script>

<template>
  <section v-if="shots.length" class="shots-block" aria-label="Screenshots">
    <div class="shots-head">
      <h2 class="section-title"><AppIcon name="image" /> Screenshots</h2>
      <RouterLink v-if="shots.length > LIMIT" class="btn ghost small" :to="`/game/${rom.id}/media/screenshots`">
        Show all {{ shots.length }}
      </RouterLink>
    </div>
    <div class="shots-grid">
      <button
        v-for="(shot, position) in shots.slice(0, LIMIT)"
        :key="shot.key"
        class="shots-open"
        type="button"
        :aria-label="`Open screenshot ${position + 1} of ${shots.length}`"
        @click="index = position"
      >
        <img :src="shot.url" alt="" loading="lazy" @error="broken.add(shot.key)">
      </button>
    </div>
    <ScreenshotGallery v-model:index="index" :shots="shots" :title="rom.name" />
  </section>
</template>

<style scoped>
.shots-block { margin: 26px 0 24px; }
.shots-head { display: flex; align-items: center; gap: 14px; margin-bottom: 12px; }
.shots-head .section-title { flex: 1; margin: 0; }
.shots-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 12px; }
.shots-open { display: block; padding: 0; border: 1px solid var(--line); border-radius: 10px; overflow: hidden; background: var(--panel-2); cursor: zoom-in; }
.shots-open:hover { border-color: color-mix(in srgb, var(--cyan) 50%, transparent); }
.shots-open:focus-visible { outline: 2px solid var(--accent, var(--cyan)); outline-offset: 2px; }
.shots-open img { display: block; width: 100%; aspect-ratio: 4 / 3; object-fit: cover; }
@media (max-width: 520px) { .shots-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; } }
</style>
