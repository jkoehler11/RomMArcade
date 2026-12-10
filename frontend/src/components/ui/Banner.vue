<script setup lang="ts">
import AppIcon from './AppIcon.vue'

withDefaults(
  defineProps<{
    tone?: 'warn' | 'bad' | 'ok' | 'info'
    title?: string
    text?: string
    compact?: boolean
    /** Machine text for the Details disclosure; never the main sentence. */
    detail?: string
  }>(),
  {
    tone: 'warn',
    title: '',
    text: '',
    compact: false,
    detail: '',
  },
)
</script>

<template>
  <div class="bios-banner" :class="[tone, { compact }]">
    <AppIcon :name="tone === 'bad' ? 'alert' : tone === 'ok' ? 'check' : 'info'" />
    <div class="txt">
      <b v-if="title">{{ title }}</b>
      <div v-if="text">{{ text }}</div>
      <slot />
      <details v-if="detail">
        <summary>Details</summary>
        <p class="raw">{{ detail }}</p>
      </details>
    </div>
    <slot name="action" />
  </div>
</template>
