<script setup lang="ts">
import type { Platform } from '@/api/types'
import { plural } from '@/lib/format'
import PlatformCard from '@/components/ui/PlatformCard.vue'

/**
 * One company's shelf: every platform that company made, wrapped into as many
 * rows as the window needs.  The systems used to sit in one sideways-scrolling
 * row with arrows, which hid everything past the fold behind a scrollbar.
 */
defineProps<{ name: string; platforms: Platform[]; games: number }>()
</script>

<template>
  <section class="company-block">
    <div class="company-head">
      <h2><RouterLink :to="`/company/${encodeURIComponent(name)}`">{{ name }}</RouterLink></h2>
      <span class="count">{{ plural(platforms.length, 'system') }}</span>
      <span class="company-games">{{ plural(games, 'game') }}</span>
    </div>
    <div class="company-track">
      <PlatformCard v-for="platform in platforms" :key="platform.id" :platform="platform" />
    </div>
  </section>
</template>
