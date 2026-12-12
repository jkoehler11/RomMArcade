<script setup lang="ts">
/**
 * The desktop window's own titlebar, drawn only when the shell created a
 * frameless window (`/api/status` → `window.frameless`).
 *
 * The strip is the drag region and every control in it opts out; a drag region
 * over a control is a control nobody can click.  The window controls are
 * backend calls, not DOM: the webview window owns the frame, exactly like F11
 * already does.
 */
import { ref } from 'vue'
import { api } from '@/api/client'
import AppIcon from '@/components/ui/AppIcon.vue'

const busy = ref<'' | 'min' | 'max' | 'close'>('')

/**
 * Native chrome toggles maximise on a double-click of the titlebar; a strip
 * that cannot reads as broken in a way the look cannot compensate for.  A
 * double-click that starts on a control is that control's.
 */
function onDoubleClick(event: MouseEvent): void {
  if ((event.target as HTMLElement).closest('[data-no-drag]')) return
  void run('maximize')
}

async function run(action: 'minimize' | 'maximize' | 'close'): Promise<void> {
  busy.value = action === 'minimize' ? 'min' : action === 'maximize' ? 'max' : 'close'
  try {
    await api.windowAction(action)
  } finally {
    busy.value = ''
  }
}
</script>

<template>
  <div class="titlebar" data-drag-region @dblclick="onDoubleClick">
    <RouterLink class="titlebar-brand" to="/" aria-label="RomMArcade library" data-no-drag>
      <span class="brand-glyph"><AppIcon name="cart" :size="14" /></span>
      <span class="brand-text"><b>RomM</b><em>Arcade</em></span>
    </RouterLink>
    <div class="window-controls" role="toolbar" aria-label="Window">
      <button type="button" data-no-drag :disabled="busy !== ''" aria-label="Minimize" @click="run('minimize')">
        <span class="glyph-min" aria-hidden="true" />
      </button>
      <button type="button" data-no-drag :disabled="busy !== ''" aria-label="Maximize" @click="run('maximize')">
        <span class="glyph-max" aria-hidden="true" />
      </button>
      <button type="button" data-no-drag class="close" :disabled="busy !== ''" aria-label="Close" @click="run('close')">
        <span class="glyph-close" aria-hidden="true" />
      </button>
    </div>
  </div>
</template>

<style scoped>
.titlebar {
  display: flex; align-items: center; gap: .75rem;
  height: 42px; padding: 0 .5rem 0 .75rem;
  border-bottom: 1px solid var(--line, #22303d);
  background: var(--panel, #0b1219);
  /* Chromium (the Windows host) drags from here; WebKitGTK ignores the
     property, which is why the GTK path needs a shim before this ships on. */
  -webkit-app-region: drag;
  user-select: none;
}
.titlebar :is(a, button) { -webkit-app-region: no-drag; }
.titlebar-brand { display: inline-flex; align-items: center; gap: .5rem; text-decoration: none; color: inherit; font-size: .8125rem; }
.window-controls { margin-left: auto; display: flex; gap: 2px; }
.window-controls button {
  width: 42px; height: 34px; border: 0; border-radius: 10px; cursor: pointer;
  background: transparent; color: var(--muted, #93a7b8); display: grid; place-items: center;
}
.window-controls button:hover { color: inherit; background: rgb(244 248 252 / .07); }
.window-controls .close:hover { background: #c42b1c; color: #fff; }
.glyph-min, .glyph-max, .glyph-close { display: block; width: 10px; height: 10px; }
.glyph-min { border-top: 1.3px solid currentColor; height: 0; }
.glyph-max { border: 1.3px solid currentColor; border-radius: 2px; }
.glyph-close {
  background:
    linear-gradient(45deg, transparent 45%, currentColor 45%, currentColor 55%, transparent 55%),
    linear-gradient(-45deg, transparent 45%, currentColor 45%, currentColor 55%, transparent 55%);
}
</style>
