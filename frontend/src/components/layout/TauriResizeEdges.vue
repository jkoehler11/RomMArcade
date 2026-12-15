<script setup lang="ts">
/**
 * Invisible draggable borders for the frameless Tauri window.
 *
 * A frameless window has no system chrome to grab, so eight thin overlays
 * call Tauri's own `startResizeDragging` with the edge they sit on.  The
 * component renders nothing outside the Tauri shell.
 */
import { isTauri, tauriResize, type ResizeDirection } from '@/lib/tauri'

const tauri = isTauri()
const edges: Array<{ name: string; direction: ResizeDirection }> = [
  { name: 'n', direction: 'North' },
  { name: 's', direction: 'South' },
  { name: 'e', direction: 'East' },
  { name: 'w', direction: 'West' },
  { name: 'ne', direction: 'NorthEast' },
  { name: 'nw', direction: 'NorthWest' },
  { name: 'se', direction: 'SouthEast' },
  { name: 'sw', direction: 'SouthWest' },
]

function start(direction: ResizeDirection): void {
  void tauriResize(direction)
}
</script>

<template>
  <div v-if="tauri" class="tauri-resize" aria-hidden="true">
    <div
      v-for="edge in edges"
      :key="edge.name"
      class="edge"
      :class="`edge-${edge.name}`"
      @pointerdown.prevent="start(edge.direction)"
    />
  </div>
</template>

<style scoped>
.tauri-resize { position: fixed; inset: 0; z-index: 9999; pointer-events: none; }
.edge { position: absolute; pointer-events: auto; }
.edge-n { top: 0; left: 8px; right: 8px; height: 4px; cursor: ns-resize; }
.edge-s { bottom: 0; left: 8px; right: 8px; height: 4px; cursor: ns-resize; }
.edge-e { top: 8px; bottom: 8px; right: 0; width: 4px; cursor: ew-resize; }
.edge-w { top: 8px; bottom: 8px; left: 0; width: 4px; cursor: ew-resize; }
.edge-ne { top: 0; right: 0; width: 8px; height: 8px; cursor: nesw-resize; }
.edge-nw { top: 0; left: 0; width: 8px; height: 8px; cursor: nwse-resize; }
.edge-se { bottom: 0; right: 0; width: 8px; height: 8px; cursor: nwse-resize; }
.edge-sw { bottom: 0; left: 0; width: 8px; height: 8px; cursor: nesw-resize; }
</style>
