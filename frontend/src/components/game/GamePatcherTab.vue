<script setup lang="ts">
import { computed, ref } from 'vue'
import Select from 'primevue/select'
import InputText from 'primevue/inputtext'
import { api } from '@/api/client'
import type { PatchResult, RomDetail } from '@/api/types'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { fmtBytes } from '@/lib/format'
import AppIcon from '../ui/AppIcon.vue'

const props = defineProps<{ rom: RomDetail }>()
const status = useStatusStore()
const toasts = useToasts()

const files = computed(() => props.rom.files || [])
const baseFiles = computed(() => files.value.filter((row) => (row.category || 'game') === 'game' && row.id != null))
const patchFiles = computed(() => files.value.filter((row) => (row.category || '') === 'patch' && row.id != null))
const extensions = computed(() => (status.patcherExtensions.value || []).filter(Boolean))

const baseId = ref<number | null>(baseFiles.value[0]?.id ?? null)
const patchId = ref<number | null>(null)
const member = ref('')
const outputName = ref('')
const addToRomm = ref(false)
const upload = ref<File | null>(null)
const picker = ref<HTMLInputElement | null>(null)
const busy = ref(false)
const result = ref<PatchResult | null>(null)
const failure = ref('')

const base = computed(() => baseFiles.value.find((row) => row.id === baseId.value) || baseFiles.value[0] || null)
const members = computed(() => base.value?.archive_members || [])
const hasPatch = computed(() => Boolean(patchId.value) || Boolean(upload.value))
const ready = computed(() => Boolean(base.value) && hasPatch.value && (members.value.length <= 1 || Boolean(member.value)))
const folderHint = computed(() => props.rom.patch_folder
  ? `The patched file is saved in ${props.rom.patch_folder}.`
  : 'The patched file is saved in your Downloads folder.')
const suggested = computed(() => {
  const stem = String(base.value?.file_name || '').replace(/\.[^.]+$/, '')
  const patch = patchFiles.value.find((row) => row.id === patchId.value)
  const patchStem = String(patch?.file_name || upload.value?.name || '').replace(/\.[^.]+$/, '')
  return stem && patchStem ? `${stem} (patched-${patchStem})` : ''
})

function chooseBase(value: number): void {
  baseId.value = Number(value)
  member.value = members.value[0] || ''
}

function choosePatch(value: number): void {
  patchId.value = Number(value)
  if (value) {
    upload.value = null
    if (picker.value) picker.value.value = ''
  }
}

function chooseUpload(event: Event): void {
  const input = event.target as HTMLInputElement
  upload.value = input.files?.[0] || null
  if (upload.value) patchId.value = null
}

async function base64(file: File): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer())
  let binary = ''
  for (let offset = 0; offset < bytes.length; offset += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000))
  }
  return btoa(binary)
}

async function apply(): Promise<void> {
  if (!base.value || !ready.value) return
  busy.value = true
  result.value = null
  failure.value = ''
  try {
    const body: Record<string, unknown> = { file_id: Number(base.value.id) }
    if (upload.value) body.patch = { file_name: upload.value.name, content: await base64(upload.value) }
    else body.patch_file_id = Number(patchId.value)
    if (outputName.value.trim()) body.output_name = outputName.value.trim()
    if (members.value.length > 1 && member.value) body.archive_member = member.value
    if (addToRomm.value) body.add_to_romm = true
    const data = await api.romPatch(props.rom.id, body)
    result.value = data
    toasts.toast(data.validated === false ? 'Patch applied, but the checksum did not match' : 'Patch applied',
      data.validated === false ? 'bad' : 'good')
  } catch (error) {
    failure.value = error instanceof Error ? error.message : String(error)
    toasts.toast(failure.value, 'bad', 7000)
  } finally {
    busy.value = false
  }
}

async function copyPath(): Promise<void> {
  if (!result.value?.file) return
  try {
    await navigator.clipboard.writeText(result.value.file)
    toasts.toast('Path copied', 'good', 2500)
  } catch {
    toasts.toast(result.value.file, 'info', 8000)
  }
}
</script>

<template>
  <div class="patch-form">
    <p v-if="!baseFiles.length" class="note">RomM did not list a game file for this title, so there is nothing to patch.</p>
    <template v-else>
      <div class="patch-grid">
        <label class="field">
          <span>Game file</span>
          <Select :model-value="base?.id" :options="baseFiles" option-label="file_name" option-value="id" @update:model-value="chooseBase" />
        </label>
        <label class="field">
          <span>Patch file</span>
          <Select :model-value="patchId" :options="patchFiles" option-label="file_name" option-value="id" :placeholder="patchFiles.length ? 'Choose a patch file…' : 'No patch files in this game'" show-clear @update:model-value="choosePatch" />
        </label>
        <label class="field">
          <span>Upload a patch</span>
          <button class="btn" type="button" @click="picker?.click()"><AppIcon name="upload" /> {{ upload?.name || 'Choose a patch file' }}</button>
          <input ref="picker" type="file" class="hidden" :accept="extensions.join(',') || undefined" @change="chooseUpload">
        </label>
        <label class="field">
          <span>Output name (optional)</span>
          <InputText v-model="outputName" :placeholder="suggested" spellcheck="false" />
        </label>
        <label v-if="members.length > 1" class="field">
          <span>File inside the archive</span>
          <Select v-model="member" :options="members" />
        </label>
      </div>

      <label class="switch patch-add">
        <input v-model="addToRomm" type="checkbox">
        <span>Add the patched game to RomM too</span>
      </label>
      <p class="hint">{{ folderHint }} Adding to RomM needs roms.write and starts a platform scan.</p>

      <button class="btn primary" type="button" :disabled="!ready || busy" @click="apply">
        <span v-if="busy" class="spinner" />
        <AppIcon v-else name="pencil" />
        {{ busy ? 'Applying on RomM…' : 'Apply patch' }}
      </button>

      <p v-if="busy" class="note">RomM is applying the patch; a large disc can take a minute. Keep this page open.</p>
      <p v-if="failure" class="hint bad">{{ failure }}</p>

      <div v-if="result" class="patch-result">
        <div class="patch-done" :class="{ warn: result.validated === false }">
          <AppIcon :name="result.validated === false ? 'alert' : 'check'" />
          <div class="txt">
            <div class="t">{{ result.validated === false ? 'Patched, but the checksum didn\'t match. Test the ROM before you play it.' : 'Patch applied' }}</div>
            <div class="p mono">{{ result.file }}</div>
            <div class="sub">{{ fmtBytes(Number(result.bytes) || 0) }}<template v-if="result.patch"> · {{ result.patch }}</template></div>
          </div>
        </div>
        <button class="btn small" type="button" @click="copyPath">Copy path</button>
        <p v-if="result.romm" class="hint good">Added to RomM as {{ (result.romm as Record<string, unknown>).file }}; the platform scan is queued.</p>
      </div>
    </template>
  </div>
</template>