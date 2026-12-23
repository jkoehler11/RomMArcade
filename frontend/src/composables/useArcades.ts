/**
 * The arcades this phone linked (#626) and the machine the app shows: "" is
 * this phone, anything else is a linked arcade, and what the app does then
 * happens there (`api/machine.ts`).  One shared copy, so the
 * picker in the header and the link screen agree without a reload.
 */
import { computed, ref } from 'vue'
import { api } from '@/api/client'
import { setMachine } from '@/api/machine'
import type { ArcadeList, LinkedArcade } from '@/api/types'

const arcades = ref<LinkedArcade[]>([])
const selected = ref('')
const loaded = ref(false)

function take(list: ArcadeList): void {
  arcades.value = list.arcades || []
  selected.value = list.selected || ''
  setMachine(arcades.value.find((entry) => entry.id === selected.value) || null)
}

async function load(): Promise<void> {
  try {
    const list = await api.arcades()
    take(list)
  } catch {
    arcades.value = []
  } finally {
    loaded.value = true
  }
}

async function select(id: string): Promise<void> {
  const list = await api.arcadeSelect(id)
  take(list)
}

async function forget(id: string): Promise<void> {
  const list = await api.arcadeForget(id)
  take(list)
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
