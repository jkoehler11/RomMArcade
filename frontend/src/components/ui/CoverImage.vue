<script setup lang="ts">
import { ref, watch } from 'vue'
import type { Rom } from '@/api/types'
import AppIcon from './AppIcon.vue'

const props = withDefaults(defineProps<{
  rom: Rom
  size?: 'small' | 'large'
  loading?: 'lazy' | 'eager'
  className?: string
}>(), { size: 'small', loading: 'lazy', className: '' })

const failed = ref(false)
watch(() => props.rom.id, () => { failed.value = false })
</script>

<template>
  <div class="cover" :class="className">
    <img
      v-if="rom.cover && !failed"
      :src="`/api/cover/${rom.id}?size=${size}`"
      alt=""
      :loading="loading"
      decoding="async"
      @error="failed = true"
    >
    <div v-else class="cover-fallback">
      <div class="glyph"><AppIcon name="cart" :size="30" /></div>
      <div class="name">{{ rom.name || rom.platform_name || 'RomM' }}</div>
    </div>
    <slot />
  </div>
</template>
