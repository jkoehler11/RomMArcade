<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { emulatorIcon, emulatorIconId } from '@/lib/emulatorIcons'

const props = withDefaults(defineProps<{
  id?: string
  name?: string
  size?: number
}>(), {
  id: '',
  name: '',
  size: 18,
})

const failed = ref(false)
const src = computed(() => emulatorIcon(props.id) || emulatorIcon(props.name))
const resolvedId = computed(() => emulatorIconId(props.id) || emulatorIconId(props.name))
// These seven bundled marks are mid-tone or saturated (Xenia's gray chip, mGBA's
// purple capsule, Flycast's violet, xemu's red X, RetroArch's gray swirl,
// snes9x and DeSmuME dark outlines), so they fall below 4.5:1 against the dark
// panel at 18 px.  A light chip lifts the surround and their glyphs clear the
// floor; the bright marks get worse on a chip and stay unplated.  Key on the
// resolved id, not a substring, so aliases like xenia-emu match too.
const PLATE_IDS = new Set(['xenia', 'mgba', 'flycast', 'xemu', 'retroarch', 'snes9x', 'desmume'])
const needsPlate = computed(() => PLATE_IDS.has(resolvedId.value))
watch(src, () => { failed.value = false })
</script>

<template>
  <img
    v-if="src && !failed"
    class="name-icon emulator-name-icon"
    :class="{ 'on-plate': needsPlate }"
    :src="src"
    alt=""
    :style="{ width: `${size}px`, height: `${size}px` }"
    loading="lazy"
    @error="failed = true"
  >
</template>
