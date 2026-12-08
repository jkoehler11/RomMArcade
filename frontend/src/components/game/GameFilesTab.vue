<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useQueryClient } from '@tanstack/vue-query'
import { useConfirm } from 'primevue/useconfirm'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { RomDetail, RomFile } from '@/api/types'
import { useToasts } from '@/composables/useToasts'
import { fmtBytes } from '@/lib/format'
import AppIcon from '../ui/AppIcon.vue'

const props = defineProps<{ rom: RomDetail }>()
const router = useRouter()
const queryClient = useQueryClient()
const confirm = useConfirm()
const toasts = useToasts()

const files = computed<RomFile[]>(() => props.rom.files || [])
// Only game content counts as a ROM: a manual or a track beside it is not
// "the game", and removing one of those is the Media tab's job.
const romFiles = computed(() => files.value.filter((file) => file.is_rom))
const busy = ref<number | null>(null)

/** What RomM matched, and the digest it matched, for the badge's tooltip. */
function verifiedHint(file: RomFile): string {
  const databases = (file.verified_by || []).join(', ')
  const hash = file.hashes?.sha1 || file.hashes?.md5 || file.hashes?.crc || ''
  const short = hash ? ` · ${hash.slice(0, 12)}${hash.length > 12 ? '…' : ''}` : ''
  return `${databases ? `Hash matched ${databases}` : 'Matched a ROM database'}${short}`
}

function removeFile(file: RomFile): void {
  if (file.id === null || file.id === undefined) return
  const id = Number(file.id)
  const name = file.file_name || 'this file'
  const last = Boolean(file.last_rom)
  const others = romFiles.value.length - 1
  confirm.require({
    header: last ? 'Remove the game' : 'Remove ROM file',
    message: last
      ? `This is the only ROM for ${props.rom.name}. Removing it removes the game from RomM and deletes it from the server's disk; a copy installed on this machine is left alone.`
      : `Remove ${name} from RomM? The file is deleted from the server's disk, and the game keeps its other ${others === 1 ? 'file' : `${others} files`}.`,
    icon: 'pi pi-exclamation-triangle',
    acceptLabel: last ? 'Remove game' : 'Remove file',
    rejectLabel: 'Cancel',
    acceptClass: 'p-button-danger',
    accept: () => void remove(id, last),
  })
}

async function remove(fileId: number, last: boolean): Promise<void> {
  busy.value = fileId
  try {
    const result = await api.deleteRomFile(props.rom.id, fileId)
    if (result.game_removed) {
      toasts.toast(`${props.rom.name} was removed from RomM`, 'good')
      // The game page's subject no longer exists: drop its cache and leave a
      // page that still does. A route change would only fetch a 404 otherwise.
      queryClient.removeQueries({ queryKey: keys.rom(props.rom.id) })
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: keys.romsRoot }),
        queryClient.invalidateQueries({ queryKey: keys.platforms }),
        queryClient.invalidateQueries({ queryKey: keys.installs }),
      ])
      const slug = props.rom.platform_fs_slug || props.rom.platform_slug || ''
      await router.replace(slug ? `/platform/${slug}` : '/')
    } else {
      toasts.toast(`${result.removed.file_name || 'File'} removed`, 'good')
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: keys.rom(props.rom.id) }),
        queryClient.invalidateQueries({ queryKey: keys.romsRoot }),
      ])
    }
  } catch (error) {
    const text = error instanceof Error ? error.message : String(error)
    toasts.toast(last ? `${text} The game is still on RomM.` : text, 'bad')
  } finally {
    busy.value = null
  }
}
</script>

<template>
  <div class="file-list">
    <p v-if="!files.length" class="note">RomM did not list individual files for this game.</p>
    <div v-for="file in files" :key="`${file.id}-${file.file_name}`" class="file-row">
      <AppIcon name="folder" :size="15" />
      <span class="n" :title="file.file_name">{{ file.file_name || 'file' }}</span>
      <span
        v-if="file.is_rom && file.verified"
        class="file-check ok"
        :title="verifiedHint(file)"
      >
        <AppIcon name="verified" :size="13" />
        Verified<span v-if="(file.verified_by || []).length"> · {{ (file.verified_by || []).join(', ') }}</span>
      </span>
      <span
        v-else-if="file.is_rom"
        class="file-check none"
        title="RomM matched no ROM database to this game"
      >Not verified</span>
      <span class="chip">{{ file.category || 'game' }}</span>
      <span>{{ fmtBytes(Number(file.size) || 0) }}</span>
      <span v-if="file.missing_from_fs" class="chip warn">missing on disk</span>
      <span v-if="file.archive_members?.length" class="note">{{ file.archive_members.length }} member{{ file.archive_members.length === 1 ? '' : 's' }}</span>
      <button
        v-if="file.is_rom && file.id !== null && file.id !== undefined"
        class="icon-btn danger"
        type="button"
        :disabled="busy === Number(file.id)"
        :title="file.last_rom ? 'Remove the game — this is its only ROM' : `Remove ${file.file_name || 'this file'}`"
        :aria-label="file.last_rom ? `Remove the game ${rom.name}` : `Remove ${file.file_name || 'this file'}`"
        @click="removeFile(file)"
      >
        <AppIcon name="trash" :size="14" />
      </button>
      <!-- Hold the action column so sizes line up under a row without one. -->
      <span v-else class="file-action-gap" aria-hidden="true" />
    </div>
  </div>
</template>

<style scoped>
/* The row carries a chip, a validation badge and an action now: let it wrap
   instead of pushing the trash button off a narrow window. */
.file-row { flex-wrap: wrap; row-gap: 6px; }
.file-check {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-family: var(--mono);
  font-size: 11px;
  letter-spacing: .04em;
  white-space: nowrap;
  color: var(--green);
}
.file-check.none { color: var(--muted-2); }
.file-action-gap { width: 30px; flex: none; }
.file-row .icon-btn:disabled { opacity: .4; cursor: progress; }
</style>
