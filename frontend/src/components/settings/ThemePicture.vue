<script setup lang="ts">
/** The app in small, in a theme's own colors. */
import type { AppTheme } from '@/lib/appTheme'

defineProps<{ theme: AppTheme }>()
/** The built-in look, for a picture of it while another theme is on. */
const BUILT_IN = {
  '--bg': '#0b1220', '--panel': '#0f1829', '--panel-3': '#1b2842', '--line': 'rgba(244, 248, 252, .10)',
  '--text': '#f4f8fc', '--muted': '#a9b4c4', '--cyan': '#34f2e8', '--magenta': '#ff4fd8',
}
</script>

<template>
  <svg class="theme-picture" viewBox="0 0 240 135" aria-hidden="true" :style="theme.id ? theme.tokens : BUILT_IN">
    <rect width="240" height="135" class="bg" />
    <rect width="52" height="135" class="panel" /><path d="M52.5 0V135" class="line" />
    <rect x="9" y="11" width="26" height="6" rx="3" class="text" />
    <rect x="6" y="26" width="40" height="11" rx="4" class="raised" /><rect x="11" y="30" width="22" height="3.5" rx="1.75" class="accent" />
    <rect v-for="y in [46, 59, 72]" :key="y" x="11" :y="y" width="26" height="3.5" rx="1.75" class="muted" />
    <rect x="64" y="12" width="62" height="8" rx="4" class="text" /><rect x="64" y="25" width="98" height="4" rx="2" class="muted" />
    <rect x="196" y="12" width="32" height="13" rx="4" class="accent" />
    <g v-for="(x, at) in [64, 107, 150, 193]" :key="x">
      <rect :x="x" y="42" width="35" height="46" rx="4" class="raised" />
      <circle :cx="x + 17.5" cy="62" r="7" :class="at % 2 ? 'second' : 'accent'" />
      <rect :x="x" y="94" width="27" height="4" rx="2" class="text" /><rect :x="x" y="102" width="18" height="3" rx="1.5" class="muted" />
    </g>
    <rect x="64" y="116" width="164" height="19" rx="4" class="panel" />
  </svg>
</template>

<style scoped>
.theme-picture { width: 100%; height: auto; border-radius: 8px; border: 1px solid var(--line); }
.bg { fill: var(--bg); }
.panel { fill: var(--panel); }
.raised { fill: var(--panel-3); }
.line { stroke: var(--line); }
.text { fill: var(--text); }
.muted { fill: var(--muted); }
.accent { fill: var(--cyan); }
.second { fill: var(--magenta); }
</style>
