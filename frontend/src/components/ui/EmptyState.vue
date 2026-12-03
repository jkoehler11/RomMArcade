<script setup lang="ts">
import type { IconName } from './icons'
import AppIcon from './AppIcon.vue'

withDefaults(defineProps<{ glyph?: IconName; title: string; body?: string }>(), {
  glyph: 'cart',
  body: '',
})
</script>

<template>
  <div class="empty">
    <div class="glyph"><AppIcon :name="glyph" :size="26" /></div>
    <h3>{{ title }}</h3>
    <p v-if="body">{{ body }}</p>
    <slot />
  </div>
</template>
