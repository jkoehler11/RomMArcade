<script setup lang="ts">
/**
 * The frame both no-backend states share (#461): the window's drag band and
 * its three controls, and a single `<main>` landmark.  No sidebar, no search
 * box, no router, and nothing behind it that would call `/api/*`.
 */
import { ref } from 'vue'
import WindowControls from '@/components/layout/WindowControls.vue'
import TauriResizeEdges from '@/components/layout/TauriResizeEdges.vue'
import { isAndroidShell, isTauri } from '@/lib/tauri'

defineProps<{ labelledBy: string }>()
const chrome = ref<InstanceType<typeof WindowControls> | null>(null)
const tauriShell = isTauri() && !isAndroidShell()

function dragFrom(event: PointerEvent): void {
  chrome.value?.dragFrom(event)
}

function maximizeFrom(event: MouseEvent): void {
  chrome.value?.maximizeFrom(event)
}
</script>

<template>
  <div class="no-backend-frame">
    <TauriResizeEdges />
    <header
      class="topbar frameless bar"
      data-drag-region
      @pointerdown="dragFrom"
      @dblclick="maximizeFrom"
    >
      <WindowControls ref="chrome" :movable="tauriShell" :controls="tauriShell" :preview="false" />
    </header>
    <main class="no-backend" :aria-labelledby="labelledBy">
      <slot />
    </main>
  </div>
</template>

<style scoped>
.no-backend-frame { min-height: var(--app-height); display: flex; flex-direction: column; }
/* The same 44 px band AppShell draws when frameless: controls right, the rest
   of the bar is the drag region. */
.bar {
  position: sticky; top: 0; z-index: 30;
  display: flex; align-items: center; gap: .5rem;
  height: 44px; padding: 4px 8px;
  background: var(--bg, #070c14);
  border-bottom: 1px solid var(--line, #22303d);
  -webkit-app-region: drag; cursor: default; user-select: none;
}
.no-backend {
  flex: 1 1 auto; display: grid; place-items: center;
  padding: clamp(22px, 3.2vw, 44px) clamp(16px, 3vw, 34px);
}
.no-backend :deep(.empty) { width: min(680px, 100%); }
</style>
