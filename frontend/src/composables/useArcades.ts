/**
 * The arcades this phone linked (#626) and the machine the app shows: "" is
 * this phone, anything else is a linked arcade.  One shared copy, so the
 * picker in the header and the link screen agree without a reload.
 */
import { computed, ref } from 'vue'
import { api } from '@/api/client'
import type { LinkedArcade } from '@/api/types'

const arcades = ref<LinkedArcade[]>([])
const selected = ref('')
const loaded = ref(false)

async function load(): Promise<void> {
  try {
    const list = await api.arcades()
    arcades.value = list.arcades || []
    selected.value = list.selected || ''
  } catch {
    arcades.value = []
  } finally {
    loaded.value = true
  }
}

async function select(id: string): Promise<void> {
  const list = await api.arcadeSelect(id)
  arcades.value = list.arcades || []
  selected.value = list.selected || ''
}

async function forget(id: string): Promise<void> {
  const list = await api.arcadeForget(id)
  arcades.value = list.arcades || []
  selected.value = list.selected || ''
}

export function useArcades() {
  return {
    arcades,
    selected,
    loaded,
    current: computed(() => arcades.value.find((entry) => entry.id === selected.value) || null),
    load,
    select,
    forget,
  }
}
