<script setup lang="ts">
/**
 * Updates is a destination on the sidebar, not a sheet from the top bar:
 * RomMArcade and the emulators live here, with the app update's download
 * progress and restart notes staying put while a person navigates.
 */
import { computed } from 'vue'
import { useUpdatesStore } from '@/composables/useUpdates'
import PageHeader from '@/components/ui/PageHeader.vue'
import UpdatesPanel from '@/components/layout/UpdatesPanel.vue'

const updates = useUpdatesStore()

const summary = computed(() => {
  const count = updates.availableCount.value
  if (count) return `${updates.badgeTitle.value} available.`
  const info = updates.info.value
  const emulators = updates.emulatorUpdates.value
  if (info?.error) return 'Could not check RomMArcade for updates.'
  if (!info || !emulators) return 'Checking RomMArcade and the installed emulators for updates.'
  return 'RomMArcade and the installed emulators are on their latest releases.'
})
</script>

<template>
  <PageHeader
    eyebrow="On this machine"
    title="Updates"
    :sub="summary"
  />
  <UpdatesPanel />
</template>
