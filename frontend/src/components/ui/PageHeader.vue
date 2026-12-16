<script setup lang="ts">
withDefaults(defineProps<{ title?: string; sub?: string; eyebrow?: string }>(), {
  title: '',
  sub: '',
  eyebrow: '',
})
</script>

<template>
  <div class="page-head">
    <div class="grow">
      <p v-if="eyebrow" class="eyebrow">{{ eyebrow }}</p>
      <h1 class="page-title" :class="{ 'with-icon': Boolean($slots.icon) }">
        <slot name="icon" />
        <span>{{ title }}<slot name="title" /></span>
      </h1>
      <p v-if="sub || $slots.sub" class="page-sub">
        <slot name="sub">{{ sub }}</slot>
      </p>
    </div>
    <div v-if="$slots.actions" class="page-actions">
      <slot name="actions" />
    </div>
  </div>
</template>
