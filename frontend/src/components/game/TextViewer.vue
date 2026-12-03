<script setup lang="ts">
import { ref, watch } from 'vue'

const props = defineProps<{ url: string }>()
const text = ref('')
const error = ref('')
const loading = ref(true)

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const response = await fetch(props.url, { cache: 'no-store' })
    if (!response.ok) throw new Error(`the file answered ${response.status}`)
    const body = await response.text()
    text.value = body.trim()
      ? body.length > 900_000
        ? `${body.slice(0, 900_000)}\n\n… truncated here — download the file to read the rest.`
        : body
      : 'This file is empty.'
  } catch (err) {
    error.value = err instanceof Error ? err.message : String(err)
  } finally {
    loading.value = false
  }
}

watch(() => props.url, () => void load(), { immediate: true })
</script>

<template>
  <div class="doc-text-wrap">
    <p v-if="loading" class="doc-status"><span class="spinner" /> Loading…</p>
    <p v-else-if="error" class="bad">Could not load this document ({{ error }}).</p>
    <pre v-else class="doc-text">{{ text }}</pre>
  </div>
</template>
