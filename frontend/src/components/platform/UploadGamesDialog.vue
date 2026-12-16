<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useQueryClient } from '@tanstack/vue-query'
import Dialog from 'primevue/dialog'
import type { Platform } from '@/api/types'
import { useUploadsStore, type UploadItem } from '@/composables/useUploads'
import { keys } from '@/api/keys'
import { fmtBytes } from '@/lib/format'
import AppIcon from '../ui/AppIcon.vue'
import PlatformNameIcon from '../ui/PlatformNameIcon.vue'

const props = defineProps<{ visible: boolean; platform: Platform }>()
const emit = defineEmits<{ 'update:visible': [visible: boolean]; uploaded: [] }>()

const uploads = useUploadsStore()
const queryClient = useQueryClient()
const queue = ref<UploadItem[]>([])
const running = ref(false)
const progress = ref('')
const dragDepth = ref(0)
const over = computed(() => dragDepth.value > 0)
const picker = ref<HTMLInputElement | null>(null)

const ACCEPT = '.zip,.7z,.iso,.chd,.cue,.bin,.img,.gdi,.cdi,.rvz,.wbfs,.wia,.nsp,.xci,.3ds,.cia,.gba,.gbc,.gb,.nes,.sfc,.smc,.z64,.n64,.v64,.md,.gen,.sms,.gg,.pce,.ngp,.ws,.lnx,.a26,.a52,.a78,.j64,.jag,.32x,.vb,.rom,.dsk,.tap,.tzx,.adf,.st,.stx,.ipf,.hdv,.dol,.elf,.gcm,.wad,.xiso,.pbp,.cso,.mds,.mdf,.toc,.ccd,.sub,.dat'
const label = computed(() => props.platform.display_name || props.platform.name || props.platform.fs_slug || 'this platform')
const canStart = computed(() => !running.value && queue.value.some((item) => item.state !== 'done'))

watch(() => props.visible, (open) => {
  if (!open) return
  queue.value = []
  progress.value = ''
  dragDepth.value = 0
})

function addFiles(files: FileList | File[] | null): void {
  if (!files || !files.length) return
  uploads.addToQueue(queue.value, [...files], props.platform)
}

function onPick(event: Event): void {
  const input = event.target as HTMLInputElement
  addFiles(input.files)
  input.value = ''
}

/**
 * The whole sheet accepts a drop, not just the dashed box.  The counter keeps
 * the highlight steady while the pointer crosses child elements, and the
 * webview's native drop interception is disabled in tauri.conf.json so these
 * HTML5 events arrive in the desktop shell at all.
 */
function hasFiles(event: DragEvent): boolean {
  const types = Array.from(event.dataTransfer?.types || [])
  return types.includes('Files')
}

function onDragEnter(event: DragEvent): void {
  if (!hasFiles(event)) return
  dragDepth.value += 1
}

function onDragOver(event: DragEvent): void {
  if (!hasFiles(event)) return
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy'
}

function onDragLeave(event: DragEvent): void {
  if (!hasFiles(event)) return
  dragDepth.value = Math.max(0, dragDepth.value - 1)
}

function onDrop(event: DragEvent): void {
  dragDepth.value = 0
  addFiles(event.dataTransfer?.files || null)
}

function remove(item: UploadItem): void {
  uploads.remove(item, queue.value)
}

function cancel(item: UploadItem): void {
  uploads.cancel(item)
}

async function start(): Promise<void> {
  if (running.value) return
  running.value = true
  progress.value = ''
  try {
    const result = await uploads.uploadAll(queue.value, props.platform, (done, total, failed) => {
      progress.value = `${done} of ${total} uploaded${failed ? `, ${failed} failed` : ''}`
    })
    if (result.uploaded) {
      progress.value = `${result.uploaded} uploaded. RomM is scanning ${label.value}.`
      await queryClient.invalidateQueries({ queryKey: keys.romsRoot })
      await queryClient.invalidateQueries({ queryKey: keys.platforms })
      emit('uploaded')
      emit('update:visible', false)
    } else {
      const first = queue.value.find((item) => item.state === 'error')
      progress.value = first?.message || (result.skipped ? 'Upload canceled.' : 'Nothing was uploaded.')
    }
  } finally {
    running.value = false
  }
}
</script>

<template>
  <Dialog
    :visible="visible"
    modal
    :style="{ width: 'min(640px, calc(100vw - 28px))' }"
    :draggable="false"
    @update:visible="emit('update:visible', $event)"
  >
    <template #header>
      <div class="dialog-title name-line">
        <PlatformNameIcon :platform="platform" :size="20" />
        <span>Upload to {{ label }}</span>
      </div>
    </template>
    <div
      class="stack upload-sheet"
      :class="{ dragging: over }"
      @dragenter.prevent="onDragEnter"
      @dragover.prevent="onDragOver"
      @dragleave.prevent="onDragLeave"
      @drop.prevent="onDrop"
    >
      <p class="note">
        The file lands in RomM's folder for this platform and RomM scans it straight away. A .zip
        stays a single game: RomM reads inside it, and it is unpacked when you install. Close this
        sheet and the transfer keeps going in Activities.
      </p>

      <label class="upload-drop" :class="{ over }">
        <AppIcon name="upload" :size="20" />
        <span>Choose files, or drop them anywhere in this sheet. They go into RomM's {{ label }} folder.</span>
        <input ref="picker" type="file" multiple class="hidden" :accept="ACCEPT" @change="onPick">
      </label>

      <div v-if="queue.length" class="upload-queue">
        <div v-for="item in queue" :key="item.id" class="upload-row" :data-state="item.state">
          <div class="upload-name" :title="item.name">{{ item.name }}</div>
          <div class="upload-size">{{ fmtBytes(item.size) }}</div>
          <div class="upload-bar"><i :style="{ width: `${item.percent}%` }" /></div>
          <div class="upload-status">
            {{ item.state === 'done' ? 'Uploaded'
              : item.state === 'error' ? 'Failed'
                : item.state === 'canceled' ? 'Canceled'
                  : item.state === 'uploading' ? `${Math.round(item.percent)}%`
                    : item.state === 'processing' ? '100% · processing'
                      : item.state === 'scanning' ? 'Scanning'
                        : 'Queued' }}
          </div>
          <button
            v-if="item.state === 'queued'"
            class="upload-remove"
            type="button"
            title="Remove from the queue"
            aria-label="Remove from the queue"
            @click="remove(item)"
          >
            <AppIcon name="close" :size="13" />
          </button>
          <button
            v-else-if="item.state === 'uploading'"
            class="upload-remove"
            type="button"
            title="Cancel the upload"
            aria-label="Cancel the upload"
            @click="cancel(item)"
          >
            <AppIcon name="close" :size="13" />
          </button>
          <span v-else class="upload-remove" />
        </div>
      </div>

      <p v-if="progress" class="note">{{ progress }}</p>

      <div class="row end" style="margin-top:6px">
        <button class="btn ghost" type="button" title="Close; uploads keep running in Activities" @click="emit('update:visible', false)">
          Close
        </button>
        <button class="btn primary" type="button" :disabled="!canStart" @click="start">
          <span v-if="running" class="spinner" />
          <AppIcon v-else name="upload" />
          {{ running ? 'Uploading…' : 'Upload' }}
        </button>
      </div>
    </div>
  </Dialog>
</template>

<style scoped>
.stack { display: grid; gap: 10px; }
.upload-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.upload-bar { height: 4px; border-radius: 4px; background: var(--line-soft); overflow: hidden; }
.upload-bar i { display: block; height: 100%; background: var(--cyan); }
</style>