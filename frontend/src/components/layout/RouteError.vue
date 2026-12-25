<script setup lang="ts">
import { onErrorCaptured, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import AppIcon from '../ui/AppIcon.vue'

/**
 * One broken view should not leave an empty page with no explanation.  Catch a
 * render/setup error here, show the message, and give the route a way back.
 */
const route = useRoute()
const error = ref('')

onErrorCaptured((err) => {
  error.value = err instanceof Error ? (err.stack || err.message) : String(err)
  console.error('[route]', err)
  return false
})

watch(() => route.fullPath, () => { error.value = '' })

function reload(): void {
  location.reload()
}
</script>

<template>
  <div v-if="error" class="route-error">
    <div class="glyph"><AppIcon name="alert" :size="26" /></div>
    <h3>This screen could not be drawn</h3>
    <p>The rest of RomMArcade is still running. Reloading the window usually clears it.</p>
    <pre>{{ error }}</pre>
    <button class="btn primary" type="button" @click="reload">
      <AppIcon name="refresh" /> Reload
    </button>
  </div>
  <slot v-else />
</template>

<style scoped>
.route-error {
  display: grid;
  justify-items: start;
  gap: 10px;
  max-width: 820px;
  padding: 26px;
  border: 1px solid var(--line);
  border-radius: 12px;
  background: var(--panel);
}
.route-error .glyph { width: 44px; height: 44px; border-radius: 10px; display: grid; place-items: center; background: color-mix(in srgb, var(--red) 8%, transparent); color: var(--red); }
.route-error h3 { margin: 0; font-size: 18px; }
.route-error p { margin: 0; color: var(--muted); }
.route-error pre { max-width: 100%; overflow: auto; margin: 0; padding: 12px; border: 1px solid var(--line-soft); border-radius: 8px; background: var(--bg-soft); color: var(--muted); font-family: var(--mono); font-size: 12px; white-space: pre-wrap; }
</style>
