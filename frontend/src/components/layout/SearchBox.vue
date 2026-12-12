<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useDebounceFn, useEventListener } from '@vueuse/core'
import AppIcon from '../ui/AppIcon.vue'

const emit = defineEmits<{ open: [query: string] }>()

const route = useRoute()
const router = useRouter()
const text = ref('')
const input = ref<HTMLInputElement | null>(null)

watch(() => route.fullPath, () => {
  text.value = route.name === 'search' ? String(route.params.query || '') : ''
}, { immediate: true })

const go = useDebounceFn(() => {
  const query = text.value.trim()
  if (!query) {
    if (route.name === 'search') void router.push('/')
    return
  }
  void router.replace({ name: 'search', params: { query } })
}, 320)

function submit(): void {
  const query = text.value.trim()
  if (query) void router.replace({ name: 'search', params: { query } })
}

useEventListener(document, 'keydown', (event: KeyboardEvent) => {
  if (event.key !== '/' || event.metaKey || event.ctrlKey || event.altKey) return
  const target = event.target as HTMLElement | null
  if (target?.closest('input, textarea, select, [contenteditable="true"]')) return
  event.preventDefault()
  input.value?.focus()
})

onMounted(() => {
  if (route.name === 'search') text.value = String(route.params.query || '')
})
</script>

<template>
  <div class="searchbox">
    <AppIcon name="search" />
    <input
      ref="input"
      v-model="text"
      type="search"
      placeholder="Search the library"
      autocomplete="off"
      spellcheck="false"
      aria-label="Search the library"
      @input="go"
      @focus="emit('open', text)"
      @click="emit('open', text)"
      @keydown.enter.prevent="submit"
      @keydown.esc="text = ''; go()"
    >
    <kbd>/</kbd>
  </div>
</template>
