/**
 * A form's draft that survives a route change only while it is dirty.
 *
 * The gate sentence sends a person to Settings → Big Picture to unlock, then
 * back to retry: a navigation, and a navigation is only a remedy if the refused
 * work survives it. This app remounts every view (`App.vue` keys the router
 * view by `fullPath`), so the draft has to live outside the component.
 *
 * The rule is **dirty, not all**: keeping a clean form alive would present
 * values that an update or another tab has since changed as if they were
 * current — the stale-value-as-fact defect, one screen over from a cached
 * `authorized`. So a clean form re-seeds on every activation, and a dirty one
 * survives and is visibly unsaved.
 */
import { computed, ref, type Ref } from 'vue'

export interface FormDraft<T> {
  values: Ref<T>
  /** True while the form differs from the values it was seeded with. */
  dirty: Ref<boolean>
  /** Take the current source of truth as the new baseline. */
  reseed: () => void
  /** Call on activation: a clean form re-seeds, a dirty one is left alone. */
  onActivate: () => void
}

export function useFormDraft<T extends Record<string, unknown>>(seed: () => T): FormDraft<T> {
  const values = ref(seed()) as Ref<T>
  const baseline = ref(seed()) as Ref<T>
  const snapshot = (value: T) => JSON.stringify(value)

  const dirty = computed(() => snapshot(values.value) !== snapshot(baseline.value))

  function reseed(): void {
    values.value = seed()
    baseline.value = seed()
  }

  function onActivate(): void {
    if (!dirty.value) reseed()
  }

  return { values, dirty, reseed, onActivate }
}
