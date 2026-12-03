<script setup lang="ts">
import AppIcon from './AppIcon.vue'

withDefaults(defineProps<{ tone?: 'warn' | 'bad' | 'ok'; title?: string; text?: string }>(), {
  tone: 'warn',
  title: '',
  text: '',
})
</script>

<template>
  <div class="bios-banner" :class="tone">
    <AppIcon :name="tone === 'bad' ? 'alert' : tone === 'ok' ? 'check' : 'info'" />
    <div class="txt">
      <b v-if="title">{{ title }}</b>
      <div v-if="text">{{ text }}</div>
      <slot />
    </div>
    <slot name="action" />
  </div>
</template>
