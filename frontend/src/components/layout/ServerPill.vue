<script setup lang="ts">
import { computed } from 'vue'
import { useStatusStore } from '@/composables/useStatus'
import { hostOf } from '@/lib/format'
import { describeServer } from '@/lib/serverError'

const store = useStatusStore()
const tone = computed(() => {
  if (!store.server.value.configured) return 'bad'
  if (store.server.value.reachable) return 'ok'
  return 'bad'
})
const label = computed(() => {
  if (!store.server.value.configured) return 'No server'
  if (store.server.value.reachable) return store.server.value.name || hostOf(store.server.value.url)
  return 'Offline'
})
const title = computed(() => {
  if (!store.server.value.configured) return 'Connect a RomM server'
  if (store.server.value.reachable) return String(store.server.value.url || '')
  // The same sentence Settings uses: a refused token must not read as a bad
  // address in the pill either.
  return describeServer(store.server.value).text
})
</script>

<template>
  <RouterLink class="server-pill" :class="tone" to="/settings/server" :title="title" :aria-label="title">
    <i class="dot" />
    <span>{{ label }}</span>
  </RouterLink>
</template>
