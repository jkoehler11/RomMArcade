<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { Rom } from '@/api/types'
import { vArtLoading } from '@/lib/artLoading'

const props = withDefaults(defineProps<{
  rom: Rom
  size?: 'small' | 'large'
  loading?: 'lazy' | 'eager'
  className?: string
}>(), { size: 'small', loading: 'lazy', className: '' })

const failed = ref(false)
watch(() => props.rom.id, () => { failed.value = false })
/** No cover is a state, not a hole: the platform plate scans by system. */
const plate = computed(() => String(props.rom.platform_fs_slug || props.rom.platform_name || 'ROM').toUpperCase())
</script>

<template>
  <div class="cover" :class="className">
    <img
      v-if="rom.cover && !failed"
      v-art-loading
      :src="`/api/cover/${rom.id}?size=${size}`"
      alt=""
      :loading="loading"
      decoding="async"
      @error="failed = true"
    >
    <div v-else class="cover-fallback">
      <div class="mono-plate">{{ plate }}</div>
      <div class="name">{{ rom.name || rom.platform_name || 'RomM' }}</div>
    </div>
    <slot />
  </div>
</template>
