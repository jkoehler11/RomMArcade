<script setup lang="ts">
import { computed } from 'vue'
import { useToasts } from '@/composables/useToasts'
import AppIcon from '../ui/AppIcon.vue'

const props = withDefaults(defineProps<{ variant?: 'desk' | 'cabinet' }>(), { variant: 'desk' })
const { entries, dismiss } = useToasts()
// A ten-foot screen shows one toast at a time: two would cover the shelf
// heading, and the newest is the one the person just caused.
const shown = computed(() => (props.variant === 'cabinet' ? entries.value.slice(-1) : entries.value))
const glyph = (kind: string) => (kind === 'good' ? 'check' : kind === 'bad' ? 'alert' : 'cart')
</script>

<template>
  <Teleport to="body">
    <div class="toasts" :class="props.variant" aria-live="polite">
      <TransitionGroup name="toast">
        <div v-for="entry in shown" :key="entry.id" class="toast" :class="entry.kind">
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
