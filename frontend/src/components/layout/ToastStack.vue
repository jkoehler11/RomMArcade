<script setup lang="ts">
import { useToasts } from '@/composables/useToasts'
import AppIcon from '../ui/AppIcon.vue'

const { entries, dismiss } = useToasts()
const glyph = (kind: string) => (kind === 'good' ? 'check' : kind === 'bad' ? 'alert' : 'cart')
</script>

<template>
  <Teleport to="body">
    <div class="toasts" aria-live="polite">
      <TransitionGroup name="toast">
        <div v-for="entry in entries" :key="entry.id" class="toast" :class="entry.kind">
          <AppIcon :name="glyph(entry.kind)" />
          <div class="msg">{{ entry.message }}</div>
          <button class="close" type="button" aria-label="Dismiss" @click="dismiss(entry.id)">
            <AppIcon name="close" :size="16" />
          </button>
        </div>
      </TransitionGroup>
    </div>
  </Teleport>
</template>
