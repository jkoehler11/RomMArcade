<script setup lang="ts">
/**
 * The first-run window (#623 follow-up): setup on its own, like a new console,
 * before there is a library to show.  No sidebar, no search, no downloads:
 * the brand and the window's own controls on top, the setup in the middle,
 * where it is in the setup underneath.
 *
 * Setup is in a window of its own size, even when RomMArcade was set to open in
 * Big Picture, which takes the screen once setup is done.  It has the whole
 * screen from the start only when the command line asked for Big Picture or the
 * cabinet (#268): that machine is a TV or a cabinet, with no desktop to show.
 */
import { computed, onMounted, ref } from 'vue'
import { useStatusStore } from '@/composables/useStatus'
import WindowControls from '@/components/layout/WindowControls.vue'
import TauriResizeEdges from '@/components/layout/TauriResizeEdges.vue'
import { isAndroidShell, isTauri, tauriWindowFullscreen } from '@/lib/tauri'

const props = defineProps<{
  /** The setup's steps, for the dots under it, and the one it is on. */
  steps: number
  current: number
  /** Started from the command line as Big Picture or a cabinet. */
  fullscreen?: boolean
}>()

const status = useStatusStore()
const tauriShell = isTauri() && !isAndroidShell()
const frameless = computed(() => tauriShell || status.windowPreview.value || Boolean(status.status.value?.window?.frameless))
const chrome = ref<InstanceType<typeof WindowControls> | null>(null)

function onBarPointerDown(event: PointerEvent): void {
  if (frameless.value && !props.fullscreen) chrome.value?.dragFrom(event)
}
function onBarDoubleClick(event: MouseEvent): void {
  if (frameless.value && !props.fullscreen) chrome.value?.maximizeFrom(event)
}

onMounted(async () => {
  if (!tauriShell) return
  try {
    await tauriWindowFullscreen(props.fullscreen)
    status.setFullscreen(props.fullscreen)
  } catch {
    // A window that cannot change its size still shows the setup.
  }
})

const dots = computed(() => Array.from({ length: Math.max(0, props.steps) }, (_, index) => index))
</script>

<template>
  <div class="first-run" :class="{ 'whole-screen': props.fullscreen }" data-test="first-run">
    <TauriResizeEdges v-if="tauriShell && !props.fullscreen" />
    <div class="first-run-aurora" aria-hidden="true"><i /><i /><i /></div>
    <header class="first-run-top" @pointerdown="onBarPointerDown" @dblclick="onBarDoubleClick">
      <div class="boot-mark first-run-brand"><span>RomM</span><span>Arcade</span></div>
      <WindowControls
        v-if="frameless"
        ref="chrome"
        :movable="tauriShell || Boolean(status.status.value?.window?.movable)"
        :sizable="!props.fullscreen"
        close-question="Close the setup? You can finish it later."
        :preview="status.windowPreview.value"
        :controls="tauriShell || Boolean(status.status.value?.window?.controls)"
      />
    </header>
    <main class="first-run-stage">
      <slot />
    </main>
    <footer class="first-run-foot">
      <div v-if="dots.length > 1" class="first-run-dots" aria-hidden="true" data-test="first-run-dots">
        <i v-for="dot in dots" :key="dot" :class="{ on: dot === current, past: dot < current }" />
      </div>
    </footer>
  </div>
</template>

<style scoped>
.first-run {
  position: fixed;
  inset: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: var(--bg);
  animation: first-run-in 0.5s ease both;
}
@keyframes first-run-in {
  from { opacity: 0; }
}
.first-run-aurora {
  position: absolute;
  inset: 0;
  pointer-events: none;
  overflow: hidden;
}
.first-run-aurora i {
  position: absolute;
  width: 62%;
  height: 70%;
  border-radius: 50%;
  filter: blur(110px);
  opacity: 0.26;
}
.first-run-aurora i:nth-child(1) {
  left: -10%;
  bottom: -45%;
  background: radial-gradient(closest-side, var(--cyan), transparent);
  animation: first-run-rise 9s ease-in-out infinite alternate;
}
.first-run-aurora i:nth-child(2) {
  right: -12%;
  bottom: -48%;
  background: radial-gradient(closest-side, var(--cyan-soft), transparent);
  animation: first-run-rise 10s ease-in-out infinite alternate-reverse;
}
.first-run-aurora i:nth-child(3) {
  left: 22%;
  top: -62%;
  width: 56%;
  background: radial-gradient(closest-side, color-mix(in srgb, var(--cyan) 30%, var(--bg)), transparent);
  animation: first-run-rise 8s ease-in-out infinite alternate;
}
@keyframes first-run-rise {
  from { transform: translate(0, 12%) scale(0.92); }
  to { transform: translate(8%, 0) scale(1.08); }
}
:root[data-perf='low'] .first-run-aurora i { animation: none; }
@media (prefers-reduced-motion: reduce) {
  .first-run-aurora i { animation: none; }
}
.first-run-top {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  height: 64px;
  padding: 0 8px 0 28px;
  flex: none;
}
.first-run-brand { font-size: 18px; }
.first-run-stage {
  position: relative;
  flex: 1;
  min-height: 0;
  overflow: auto;
  display: flex;
  justify-content: center;
  /* The setup keeps its own height and sits in the middle (margin: auto). */
  align-items: flex-start;
  padding: 0 24px;
}
.first-run-stage > :deep(*) { margin: auto 0; }
/* On a TV the setup is read from a couch. */
@media (min-height: 1000px) {
  .whole-screen .first-run-stage { zoom: 1.3; }
}
@media (min-height: 1400px) {
  .whole-screen .first-run-stage { zoom: 1.8; }
}
.first-run-foot {
  position: relative;
  display: flex;
  justify-content: center;
  padding: 14px 24px 24px;
  min-height: 46px;
  flex: none;
}
.first-run-dots { display: flex; gap: 8px; }
.first-run-dots i {
  width: 8px;
  height: 8px;
  border-radius: 4px;
  background: color-mix(in srgb, var(--text) 16%, transparent);
  transition: width 0.3s ease, background 0.3s ease;
}
.first-run-dots i.past { background: color-mix(in srgb, var(--cyan) 50%, transparent); }
.first-run-dots i.on { width: 26px; background: var(--cyan); }
</style>
