<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { emulatorIcon } from '@/lib/emulatorIcons'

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
const key = computed(() => String(props.id || props.name || '').trim().toLowerCase())
// Xenia's official icon is a dark charcoal chip: give it a faint plate on the
// dark UI so its outline stays visible at 18 px.
const needsPlate = computed(() => key.value.includes('xenia'))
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
