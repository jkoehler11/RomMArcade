<script setup lang="ts">
import { computed, ref } from 'vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { useConfirm } from 'primevue/useconfirm'
import InputText from 'primevue/inputtext'
import Textarea from 'primevue/textarea'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { Note, RomDetail } from '@/api/types'
import { useToasts } from '@/composables/useToasts'
import { shortDate } from '@/lib/format'
import AppIcon from '../ui/AppIcon.vue'
import EmptyState from '../ui/EmptyState.vue'

const props = defineProps<{ rom: RomDetail }>()
const confirm = useConfirm()
const toasts = useToasts()
const queryClient = useQueryClient()
const editing = ref<Note | null>(null)
const title = ref('')
const content = ref('')
const shared = ref(false)
const saving = ref(false)

const notesQuery = useQuery({
  queryKey: computed(() => keys.romNotes(props.rom.id)),
  queryFn: () => api.romNotes(props.rom.id),
  staleTime: 15_000,
})

const data = computed(() => notesQuery.data.value)
const notes = computed(() => data.value?.notes || [])
const canWrite = computed(() => data.value?.can_write !== false)

function startEdit(note: Note): void {
  editing.value = note
  title.value = note.title
  content.value = note.content
  shared.value = Boolean(note.is_public)
}

function reset(): void {
  editing.value = null
  title.value = ''
  content.value = ''
  shared.value = false
}

async function save(): Promise<void> {
  if (!title.value.trim()) {
    toasts.toast('Give the note a title.', 'bad')
    return
  }
  saving.value = true
  try {
    const body = { title: title.value.trim(), content: content.value, is_public: shared.value }
    if (editing.value) await api.updateRomNote(props.rom.id, editing.value.id, body)
    else await api.saveRomNote(props.rom.id, body)
    reset()
    toasts.toast('Note saved to RomM', 'good')
    await queryClient.invalidateQueries({ queryKey: keys.romNotes(props.rom.id) })
    await queryClient.invalidateQueries({ queryKey: keys.rom(props.rom.id) })
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    saving.value = false
  }
}

function remove(note: Note): void {
  confirm.require({
    message: 'The note is removed from RomM for everyone who can see it. This cannot be undone.',
    header: `Delete “${note.title}”?`,
    icon: 'pi pi-exclamation-triangle',
    acceptLabel: 'Delete note',
    rejectLabel: 'Cancel',
    acceptClass: 'p-button-danger',
    accept: async () => {
      try {
        await api.deleteRomNote(props.rom.id, note.id)
        if (editing.value?.id === note.id) reset()
        toasts.toast('Note deleted', 'good')
        await queryClient.invalidateQueries({ queryKey: keys.romNotes(props.rom.id) })
      } catch (error) {
        toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
      }
    },
  })
}
</script>

<template>
  <div class="notes-pane">
    <p v-if="notesQuery.isPending.value" class="note">Reading notes from RomM…</p>
    <template v-else>
      <div v-if="!canWrite" class="bios-banner">
        <AppIcon name="info" />
        <div class="txt">{{ data?.reason || 'This pairing cannot write notes to RomM.' }}</div>
      </div>

      <div v-else class="note-editor">
        <div class="section-title small">{{ editing ? 'Edit note' : 'Write a note' }}</div>
        <InputText v-model="title" placeholder="What is this note about?" maxlength="200" />
        <Textarea v-model="content" class="note-body" rows="6" placeholder="Anything worth remembering about this game." />
        <label class="switch">
          <input v-model="shared" type="checkbox">
          <span>Share with everyone on RomM</span>
        </label>
        <div class="row end">
          <button v-if="editing" class="btn ghost" type="button" @click="reset">Cancel</button>
          <button class="btn primary" type="button" :disabled="saving" @click="save">
            <span v-if="saving" class="spinner" />
            <AppIcon v-else name="check" />
            {{ saving ? 'Saving…' : editing ? 'Save changes' : 'Save note' }}
          </button>
        </div>
      </div>

      <EmptyState
        v-if="!notes.length"
        glyph="pencil"
        title="No notes on this game yet"
        :body="canWrite
          ? 'Write one here and RomM keeps it with the game: what to remember, where you left off, which save slot is the good one.'
          : 'Notes written in RomM show up here.'"
      />

      <div v-else class="note-list">
        <article v-for="note in notes" :key="note.id" class="note-card" :class="{ mine: note.mine }">
          <header>
            <h3>{{ note.title || 'Untitled note' }}</h3>
            <div class="note-meta">
              <span class="chip" :class="note.is_public ? 'ok' : ''">
                <AppIcon v-if="note.is_public" name="globe" :size="12" />
                {{ note.is_public ? 'Shared' : 'Private' }}
              </span>
              <span v-for="tag in note.tags" :key="tag" class="chip">{{ tag }}</span>
            </div>
          </header>
          <div v-if="note.content" class="note-content">
            <p v-for="(para, index) in String(note.content).split(/\n{2,}/)" :key="index">{{ para }}</p>
          </div>
          <p v-else class="note empty">No text in this note.</p>
          <footer>
            <span class="note-stamp">
              {{ [note.username ? `by ${note.username}` : '', note.updated_at ? `updated ${shortDate(note.updated_at)}` : ''].filter(Boolean).join(' · ') }}
            </span>
            <button v-if="note.mine" class="btn ghost small" type="button" title="Edit this note" @click="startEdit(note)">
              <AppIcon name="pencil" :size="14" /> Edit
            </button>
            <button v-if="note.mine" class="btn ghost danger small" type="button" title="Delete this note" @click="remove(note)">
              <AppIcon name="trash" :size="14" />
            </button>
          </footer>
        </article>
      </div>
    </template>
  </div>
</template>
