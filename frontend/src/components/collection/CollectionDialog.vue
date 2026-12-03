<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'
import Textarea from 'primevue/textarea'
import { useConfirm } from 'primevue/useconfirm'
import { useQueryClient } from '@tanstack/vue-query'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { Collection } from '@/api/types'
import { toast } from '@/composables/useToasts'
import AppIcon from '../ui/AppIcon.vue'

const props = defineProps<{ visible: boolean; item?: Collection | null }>()
const emit = defineEmits<{ 'update:visible': [visible: boolean]; saved: [item: Collection]; deleted: [] }>()

const confirm = useConfirm()
const queryClient = useQueryClient()
const name = ref('')
const description = ref('')
const busy = ref(false)
const editing = computed(() => Boolean(props.item?.id))

watch(() => props.visible, (open) => {
  if (!open) return
  name.value = props.item?.name || ''
  description.value = props.item?.description || ''
})

async function save(): Promise<void> {
  if (!name.value.trim() || busy.value) return
  busy.value = true
  try {
    const body = { name: name.value.trim(), description: description.value.trim() }
    const result = editing.value
      ? await api.updateCollection(Number(props.item!.id), body)
      : await api.createCollection(body)
    await queryClient.invalidateQueries({ queryKey: keys.collections })
    emit('update:visible', false)
    toast(editing.value ? 'Collection saved' : 'Collection created', 'good', 3500)
    emit('saved', result.collection)
  } catch (error) {
    toast(`That collection could not be saved: ${error instanceof Error ? error.message : String(error)}`, 'bad', 6000)
  } finally {
    busy.value = false
  }
}

function remove(): void {
  if (!props.item) return
  confirm.require({
    message: `Delete “${props.item.name}”? The games stay in your library.`,
    header: 'Delete collection',
    icon: 'pi pi-exclamation-triangle',
    acceptLabel: 'Delete',
    rejectLabel: 'Cancel',
    acceptClass: 'p-button-danger',
    accept: async () => {
      try {
        await api.deleteCollection(Number(props.item!.id))
        await queryClient.invalidateQueries({ queryKey: keys.collections })
        emit('update:visible', false)
        toast('Collection deleted', 'good', 3500)
        emit('deleted')
      } catch (error) {
        toast(`That collection could not be deleted: ${error instanceof Error ? error.message : String(error)}`, 'bad', 6000)
      }
    },
  })
}
</script>

<template>
  <Dialog
    :visible="visible"
    modal
    :header="editing ? 'Rename collection' : 'New collection'"
    :style="{ width: 'min(460px, calc(100vw - 28px))' }"
    :draggable="false"
    @update:visible="emit('update:visible', $event)"
  >
    <div class="stack">
      <div class="field">
        <label for="collectionName">Name</label>
        <InputText id="collectionName" v-model="name" maxlength="80" autofocus @keydown.enter.prevent="save" />
      </div>
      <div class="field">
        <label for="collectionDescription">Description</label>
        <Textarea id="collectionDescription" v-model="description" rows="3" maxlength="200" auto-resize />
      </div>
      <div class="row between" style="margin-top:8px">
        <button v-if="editing" class="btn danger" type="button" @click="remove">
          <AppIcon name="trash" /> Delete
        </button>
        <span v-else />
        <div class="row">
          <button class="btn ghost" type="button" @click="emit('update:visible', false)">Cancel</button>
          <button class="btn primary" type="button" :disabled="!name.trim() || busy" @click="save">
            <span v-if="busy" class="spinner" />
            <AppIcon v-else name="check" />
            {{ busy ? 'Saving…' : 'Save' }}
          </button>
        </div>
      </div>
    </div>
  </Dialog>
</template>

<style scoped>
.stack { display: grid; gap: 14px; }
</style>
