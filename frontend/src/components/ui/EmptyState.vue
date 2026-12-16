<script setup lang="ts">
import type { IconName } from './icons'
import AppIcon from './AppIcon.vue'

withDefaults(defineProps<{
  glyph?: IconName
  title: string
  body?: string
  /** 'bad' marks a failure: red frame and glyph, body announced as a status. */
  tone?: 'plain' | 'bad'
  /** Machine text for the Details disclosure; never the body. */
  detail?: string
  /** Id for the heading, when a landmark points at it with aria-labelledby. */
  headingId?: string
  /** Override the body's live role; a failure is 'status' unless asked otherwise. */
  bodyRole?: 'status' | 'alert'
}>(), {
  glyph: 'cart',
  body: '',
  tone: 'plain',
  detail: '',
  headingId: '',
  bodyRole: undefined,
})
</script>

<template>
  <div class="empty" :class="tone === 'bad' ? 'bad' : ''">
    <div class="glyph"><AppIcon :name="glyph" :size="26" /></div>
    <h3 :id="headingId || undefined" :tabindex="headingId ? -1 : undefined">{{ title }}</h3>
    <p v-if="body" :role="bodyRole ?? (tone === 'bad' ? 'status' : undefined)">{{ body }}</p>
    <slot />
    <details v-if="detail">
      <summary>Details</summary>
      <p class="raw">{{ detail }}</p>
    </details>
  </div>
</template>
