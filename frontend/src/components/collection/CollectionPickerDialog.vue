<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'
import { useQueryClient } from '@tanstack/vue-query'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { Collection, RomDetail } from '@/api/types'
import { useCollectionsQuery } from '@/composables/queries'
import { useToasts } from '@/composables/useToasts'
import AppIcon from '../ui/AppIcon.vue'

const props = defineProps<{ visible: boolean; rom: RomDetail }>()
const emit = defineEmits<{ 'update:visible': [visible: boolean] }>()

const collectionsQuery = useCollectionsQuery()
const queryClient = useQueryClient()
const toasts = useToasts()
const selected = ref<Set<number>>(new Set())
const newName = ref('')
const busy = ref(false)

const mine = computed(() =>
  collectionsQuery.collections.value.filter((item) => !item.is_smart && !item.is_virtual),
)

watch(() => props.visible, (open) => {
  if (!open) return
  const holding = mine.value.filter((item) => (item.rom_ids || []).includes(Number(props.rom.id)))
  selected.value = new Set(holding.map((item) => Number(item.id)))
  newName.value = ''
  void collectionsQuery.refetch()
})

function toggle(item: Collection): void {
  const next = new Set(selected.value)
  const id = Number(item.id)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  selected.value = next
}

async function save(): Promise<void> {
  busy.value = true
  try {
    const before = new Set(mine.value
      .filter((item) => (item.rom_ids || []).includes(Number(props.rom.id)))
      .map((item) => Number(item.id)))
    const after = new Set(selected.value)
    for (const item of mine.value) {
      const id = Number(item.id)
      if (after.has(id) && !before.has(id)) await api.addToCollection(id, [Number(props.rom.id)])
      else if (!after.has(id) && before.has(id)) await api.removeFromCollection(id, [Number(props.rom.id)])
    }
    if (newName.value.trim()) {
      const created = await api.createCollection({ name: newName.value.trim() })
      if (created.collection?.id) await api.addToCollection(Number(created.collection.id), [Number(props.rom.id)])
    }
    await queryClient.invalidateQueries({ queryKey: keys.collections })
    await collectionsQuery.refetch()
    emit('update:visible', false)
    toasts.toast('Collections saved', 'good', 3500)
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad', 6000)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <Dialog
    :visible="visible"
    modal
    header="Add to collection"
    :style="{ width: 'min(460px, calc(100vw - 28px))' }"
    :draggable="false"
    @update:visible="emit('update:visible', $event)"
  >
    <div class="picker">
      <p class="note">Tick and untick as many as you like, then save. The changes go out one collection at a time.</p>
      <div class="picker-list">
        <label v-for="item in mine" :key="item.id" class="picker-row">
          <input type="checkbox" :checked="selected.has(Number(item.id))" @change="toggle(item)">
          <span class="grow">
            <span class="picker-name">{{ item.name }}</span>
            <span class="note">{{ item.description || '' }}</span>
          </span>
        </label>
        <p v-if="!mine.length" class="note">You have no collections yet; name one below.</p>
      </div>
      <div class="field">
        <label for="newCollection">New collection</label>
        <InputText id="newCollection" v-model="newName" placeholder="Name this collection with the game already in it" maxlength="80" />
      </div>
      <div class="row end">
        <button class="btn ghost" type="button" @click="emit('update:visible', false)">Cancel</button>
        <button class="btn primary" type="button" :disabled="busy" @click="save">
          <span v-if="busy" class="spinner" />
          <AppIcon v-else name="check" />
          {{ busy ? 'Saving…' : 'Save' }}
        </button>
      </div>
    </div>
  </Dialog>
</template>

<style scoped>
.picker { display: grid; gap: 14px; }
.picker-list { display: grid; gap: 4px; max-height: 320px; overflow: auto; }
.picker-row { display: flex; align-items: center; gap: 10px; padding: 8px; border-radius: 8px; cursor: pointer; }
.picker-row:hover { background: color-mix(in srgb, var(--text) 4%, transparent); }
.picker-name { display: block; font-weight: 600; }
</style>
