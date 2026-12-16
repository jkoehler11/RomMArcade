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
// These bundled marks are dark all over (Xenia's charcoal chip, mGBA's purple
// capsule, PCSX2's dark checks, Flycast's deep violet): a faint plate keeps
// their outline and inner detail visible at 18 px on the dark panel.  Key on
// the resolved id, not a substring, so aliases like xenia-emu match too.
const PLATE_IDS = new Set(['xenia', 'mgba', 'pcsx2', 'flycast'])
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
