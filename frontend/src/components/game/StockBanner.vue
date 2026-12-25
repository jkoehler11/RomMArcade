<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { Rom } from '@/api/types'

/**
 * The banner of a game that has no wide art: its console, drawn large, in a
 * light the colour of the game's own cover (or of the console, without one).
 */
const props = defineProps<{ rom: Rom; platformSlug?: string }>()

const icon = computed(() => {
  const slug = String(props.rom.platform_slug || '').trim().toLowerCase()
  const folder = String(props.rom.platform_fs_slug || props.platformSlug || '').trim().toLowerCase()
  const first = slug || folder
  if (!first) return ''
  const alt = folder && folder !== first ? `?alt=${encodeURIComponent(folder)}` : ''
  return `/api/platform-icon/${encodeURIComponent(first)}${alt}`
})
const cover = computed(() => (props.rom.cover ? `/api/cover/${props.rom.id}?size=small` : ''))
const iconFailed = ref(false)
watch(icon, () => { iconFailed.value = false })
</script>

<template>
  <div class="stock-banner" aria-hidden="true">
    <img v-if="cover || icon" class="stock-light" :class="{ 'from-console': !cover }" :src="cover || icon" alt="">
    <img v-if="icon && !iconFailed" class="stock-console" :src="icon" alt="" @error="iconFailed = true">
  </div>
</template>

<style scoped>
.stock-banner { position: absolute; inset: 0; overflow: hidden; isolation: isolate; background: var(--panel); }
/* Both pictures are also inside .hero-aura, whose own img rules these undo. */
.stock-banner .stock-light {
  position: absolute; inset: 0; width: 100%; height: 100%;
  object-fit: cover; object-position: 50% 40%;
  transform: scale(1.5); filter: blur(70px) saturate(1.5) brightness(.62); opacity: .75;
}
/* A console is mostly grey, so its few colours are pushed much further. */
.stock-banner .stock-light.from-console { transform: scale(1.1); filter: blur(60px) saturate(4.5) brightness(.6); opacity: .9; }
/* A soft lamp behind the console, so that a black one still has an outline. */
.stock-banner::before {
  content: ""; position: absolute; inset: 0; z-index: 1;
  background: radial-gradient(ellipse 32% 62% at var(--console-x, 76%) 42%, color-mix(in srgb, var(--text) 26%, transparent), color-mix(in srgb, var(--text) 0%, transparent));
}
.stock-banner .stock-console {
  position: absolute; z-index: 2; top: 42%; left: var(--console-x, 76%);
  width: auto; height: 72%; aspect-ratio: 1; object-fit: contain;
  transform: translate(-50%, -50%) rotate(-10deg);
  filter: drop-shadow(0 26px 34px rgba(0, 0, 0, .55)); opacity: 1;
}
@media (max-width: 699px) {
  .stock-banner .stock-console { top: 40%; left: var(--console-x, 50%); height: 58%; }
  .stock-banner::before { background: radial-gradient(ellipse 60% 45% at var(--console-x, 50%) 40%, color-mix(in srgb, var(--text) 28%, transparent), color-mix(in srgb, var(--text) 0%, transparent)); }
}
</style>
