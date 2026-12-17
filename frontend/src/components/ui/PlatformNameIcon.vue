<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { Platform } from '@/api/types'

const props = withDefaults(defineProps<{
  platform?: Pick<Platform, 'slug' | 'fs_slug'> | null
  slug?: string
  fsSlug?: string
  size?: number
}>(), {
  platform: null,
  slug: '',
  fsSlug: '',
  size: 18,
})

const failed = ref(false)
const primary = computed(() => String(props.slug || props.platform?.slug || props.fsSlug || props.platform?.fs_slug || '').trim().toLowerCase())
const alternate = computed(() => String(props.fsSlug || props.platform?.fs_slug || '').trim().toLowerCase())
const src = computed(() => {
  if (!primary.value) return ''
  const alt = alternate.value && alternate.value !== primary.value
    ? `?alt=${encodeURIComponent(alternate.value)}`
    : ''
  return `/api/platform-icon/${encodeURIComponent(primary.value)}${alt}`
})
watch(src, () => { failed.value = false })
</script>

<template>
  <img
    v-if="src && !failed"
    class="name-icon platform-name-icon"
    :src="src"
    alt=""
    :style="{ width: `${size}px`, height: `${size}px` }"
    loading="lazy"
    @error="failed = true"
  >
</template>
