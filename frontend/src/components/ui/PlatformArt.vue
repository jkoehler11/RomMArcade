<script setup lang="ts">
import type { Platform } from '@/api/types'
import { initials } from '@/lib/format'
import { ref, watch } from 'vue'

const props = defineProps<{ platform: Platform }>()

const NO_LOGO_LABELS: Record<string, string> = { gba: 'GBA', n64: 'N64', '3ds': '3DS', n3ds: '3DS', ps4: 'PS4', psx: 'PS1' }
const failed = ref(false)
watch(() => props.platform.slug, () => { failed.value = false })

const iconKey = String(props.platform.slug || props.platform.fs_slug || '').toLowerCase()
const altKey = String(props.platform.fs_slug || '').toLowerCase()
const monogram = NO_LOGO_LABELS[iconKey]
  || props.platform.abbreviation
  || initials(props.platform.display_name || props.platform.name || props.platform.slug)
</script>

<template>
  <div class="plat-art">
    <img
      v-if="!failed"
      class="plat-icon"
      :src="`/api/platform-icon/${encodeURIComponent(platform.slug || platform.fs_slug || '')}${altKey && altKey !== iconKey ? `?alt=${encodeURIComponent(altKey)}` : ''}`"
      alt=""
      loading="lazy"
      @error="failed = true"
    >
    <span v-else class="plat-initials">{{ monogram }}</span>
  </div>
</template>
