<script setup lang="ts">
import EmptyState from '@/components/ui/EmptyState.vue'
</script>

<template>
  <EmptyState glyph="alert" title="That page does not exist" body="The address is not a shelf in this app.">
    <RouterLink class="btn primary" to="/">Back to the library</RouterLink>
  </EmptyState>
</template>
