<script setup lang="ts">
/**
 * One action prompt: the key or button glyph beside the thing it does.
 *
 * The cabinet draws its footer prompts with this so a person reads the input
 * and its action together ("A play", "Start exit game") rather than finding a
 * separate legend that names only keys.
 */
withDefaults(defineProps<{
  input: string
  label?: string
  /** Extra context for assistive tech when the visible action is terse. */
  description?: string
}>(), {
  label: '',
  description: '',
})
</script>

<template>
  <span class="input-hint" :aria-label="description || undefined">
    <kbd class="keycap">{{ input }}</kbd>
    <span v-if="label" class="input-hint-label">{{ ` ${label}` }}</span>
  </span>
</template>

<style scoped>
.input-hint {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  white-space: nowrap;
}
.keycap {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 24px;
  height: 24px;
  padding: 0 7px;
  border: 1px solid var(--line);
  border-bottom-color: color-mix(in srgb, var(--cyan) 35%, transparent);
  border-radius: 7px;
  background: color-mix(in srgb, var(--panel-3, var(--panel-2)) 82%, transparent);
  color: var(--text);
  font-family: var(--mono);
  font-size: 11.5px;
  font-weight: 700;
  line-height: 1;
  letter-spacing: 0.01em;
}
.input-hint-label {
  color: inherit;
  font: inherit;
}
</style>
