<script setup lang="ts">
import EmptyState from '@/components/ui/EmptyState.vue'
</script>

<template>
  <EmptyState glyph="alert" title="That page doesn't exist" body="Check the address, or search the library from the bar at the top.">
    <RouterLink class="btn primary" to="/library">Back to the library</RouterLink>
  </EmptyState>
</template>
