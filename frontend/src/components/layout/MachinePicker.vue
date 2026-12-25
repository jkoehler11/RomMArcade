<script setup lang="ts">
/**
 * The phone's machine picker (#626): This phone first, then each linked
 * arcade under the name it was given.  Not shown until an arcade is linked.
 */
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { useArcades } from '@/composables/useArcades'
import { useToasts } from '@/composables/useToasts'

const router = useRouter()
const toasts = useToasts()
const { arcades, selected, select } = useArcades()

const value = computed({
  get: () => selected.value,
  set: (id: string) => void choose(id),
})

async function choose(id: string): Promise<void> {
  try {
    await select(id)
    await router.push(id ? `/arcade/${encodeURIComponent(id)}` : '/')
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  }
}
</script>

<template>
  <label v-if="arcades.length" class="machine-picker" data-no-drag>
    <span class="sr-only">Machine</span>
    <select v-model="value" aria-label="Machine">
      <option value="">This phone</option>
      <option v-for="arcade in arcades" :key="arcade.id" :value="arcade.id">{{ arcade.name }}</option>
    </select>
  </label>
</template>

<style scoped>
.machine-picker select {
  appearance: none;
  background: color-mix(in srgb, var(--bg) 60%, transparent);
  color: var(--text);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 6px 28px 6px 10px;
  font: inherit;
  font-size: 13px;
  max-width: 46vw;
  background-image: linear-gradient(45deg, transparent 50%, currentColor 50%), linear-gradient(135deg, currentColor 50%, transparent 50%);
  background-position: calc(100% - 14px) 50%, calc(100% - 9px) 50%;
  background-size: 5px 5px;
  background-repeat: no-repeat;
}
.sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; }
</style>
