<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'
import { useConfirm } from 'primevue/useconfirm'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { InstallJob, Platform } from '@/api/types'
import { usePlatformsQuery } from '@/composables/queries'
import { useDownloadsStore } from '@/composables/useDownloads'
import { useToasts } from '@/composables/useToasts'
import { fmtBytes } from '@/lib/format'
import AppIcon from '../ui/AppIcon.vue'
import PlatformNameIcon from '../ui/PlatformNameIcon.vue'
import Banner from '../ui/Banner.vue'

interface Firmware {
  id: number
  file_name: string
  file_size_bytes?: number
  installed?: boolean
  region?: string
}

interface LocalBiosFile {
  name: string
  size?: number
  region?: string
}

interface LocalBios {
  files?: LocalBiosFile[]
  folder?: string
  bios_status?: BiosStatus[]
  bios_required?: string[]
  bios_missing?: string[]
  bios_folder?: string
  message?: string
}

interface BiosStatus {
  name: string
  status: string
  path?: string
  size?: number
  actual_size?: number
  found?: string
  aliases?: string[]
  can_repair?: boolean
  region?: string
  /** Firmware that is many files: the names that make it up, and how many are enough. */
  pattern?: string
  min_files?: number
}

/** Firmware that is many files, as one row. */
interface FirmwareSet {
  entry: BiosStatus
  files: Firmware[]
  size: number
  installed: boolean
}

const props = defineProps<{ visible: boolean; platform: Platform }>()
const emit = defineEmits<{ 'update:visible': [visible: boolean] }>()

const confirm = useConfirm()
const queryClient = useQueryClient()
const toasts = useToasts()
const downloads = useDownloadsStore()
const platformsQuery = usePlatformsQuery()
const filter = ref('')
const uploading = ref(false)
const uploadingNames = ref<Set<string>>(new Set())
const busyIds = ref<Set<number>>(new Set())
const busySets = ref<Set<string>>(new Set())
const picker = ref<HTMLInputElement | null>(null)
const LIMIT = 6
const JOB_POLL_MS = 400
const JOB_ENDED = ['done', 'error', 'canceled']
let gone = false
onUnmounted(() => { gone = true })

// One hover carries the legend: four lines of prose under the list competes
// with the files the dialog is about.
const LEGEND =
  "Download copies a RomM file into this machine's BIOS folder. Delete removes a file from here or from RomM. Uploading and deleting in RomM need the firmware.write scope on your RomM client token."

const platform = computed(() =>
  platformsQuery.platforms.value.find((entry) => entry.id === props.platform.id) || props.platform,
)
// The platform list is minutes old at times; the machine's own answer is not.
const local = computed(() => {
  const now = localQuery.data.value as LocalBios | undefined
  const listed = platform.value.local || {}
  if (!now?.bios_status) return listed
  const { bios_status, bios_required = [], bios_missing = [] } = now
  return { ...listed, bios_status, bios_required, bios_missing }
})

const statuses = computed<BiosStatus[]>(() => {
  if (local.value.bios_status?.length) return local.value.bios_status as BiosStatus[]
  return (local.value.bios_required || []).map((name) => ({
    name,
    status: (local.value.bios_missing || []).includes(name) ? 'missing' : 'present',
  }))
})

const firmwareQuery = useQuery({
  queryKey: computed(() => ['firmware', props.platform.id]),
  queryFn: () => api.firmware(Number(props.platform.id)),
  enabled: computed(() => props.visible),
  staleTime: 10_000,
})
const localQuery = useQuery({
  queryKey: computed(() => ['bios-local', props.platform.id]),
  queryFn: () => api.localBios(Number(props.platform.id)),
  enabled: computed(() => props.visible),
  staleTime: 10_000,
})

const firmware = computed<Firmware[]>(() => (firmwareQuery.data.value?.firmware as Firmware[]) || [])
const localFiles = computed<LocalBiosFile[]>(() => (localQuery.data.value as LocalBios)?.files || [])
const localFolder = computed(() => (localQuery.data.value as LocalBios)?.folder || '')

const STATUS_LABEL: Record<string, string> = {
  present: 'Present', invalid: 'Wrong size', alias: 'Wrong name', misplaced: 'Wrong folder', missing: 'Missing',
  incomplete: 'Incomplete', packed: 'Still zipped',
}

/** What the emulator runs without: an optional file, or one of several where another is here. */
function optional(entry: BiosStatus): boolean {
  const needed = local.value.bios_missing
  return Boolean(needed) && entry.status === 'missing' && !needed!.includes(entry.name)
}

function statusLabel(entry: BiosStatus): string {
  return optional(entry) ? 'Optional' : STATUS_LABEL[entry.status] || entry.status
}

function inSet(entry: BiosStatus, name: string): boolean {
  const parts = (entry.pattern || '').toLowerCase().split('*').map((part) => part.replace(/[.+?^${}()|[\]\\]/g, '\\$&'))
  return Boolean(entry.pattern) && new RegExp(`^${parts.join('.*')}$`).test(name.toLowerCase())
}

const sets = computed<FirmwareSet[]>(() => statuses.value.filter((entry) => entry.pattern).map((entry) => {
  const files = firmware.value.filter((file) => inSet(entry, String(file.file_name)))
  return {
    entry,
    files,
    size: files.reduce((sum, file) => sum + (Number(file.file_size_bytes) || 0), 0),
    installed: files.length > 0 && files.every((file) => file.installed),
  }
}).filter((set) => set.files.length >= (set.entry.min_files || 1)))

function setFor(entry: BiosStatus): FirmwareSet | undefined {
  return sets.value.find((set) => set.entry.name === entry.name)
}

function regionLabel(region: string): string {
  return region.toLowerCase() === 'region-free' ? 'Region free' : region
}

function matches(name: string | undefined): boolean {
  const query = filter.value.trim().toLowerCase()
  return !query || String(name || '').toLowerCase().includes(query)
}

const rommRows = computed(() => firmware.value.filter((file) => matches(file.file_name)))
// A set is one row, until a filter asks for its files.
const rommFiles = computed(() => filter.value.trim()
  ? rommRows.value
  : rommRows.value.filter((file) => !sets.value.some((set) => inSet(set.entry, String(file.file_name)))))
const localRows = computed(() => {
  const names = new Set(firmware.value.map((file) => String(file.file_name).toLowerCase()))
  return localFiles.value.filter((file) => !names.has(String(file.name).toLowerCase()) && matches(file.name))
})
const missingRows = computed(() => {
  const names = new Set(firmware.value.map((file) => String(file.file_name).toLowerCase()))
  return statuses.value.filter((entry) => !optional(entry) && !setFor(entry) &&
    ![entry.name, ...(entry.aliases || [])].some((name) => names.has(String(name || '').toLowerCase())),
  )
})
const canRepair = computed(() => statuses.value.some((entry) => entry.can_repair))

/** The RomM firmware row that satisfies a catalogue entry, if RomM has one. */
function rommFileFor(entry: BiosStatus): Firmware | undefined {
  const names = new Set(
    [entry.name, ...(entry.aliases || [])].map((name) => String(name || '').toLowerCase()),
  )
  return firmware.value.find((file) => names.has(String(file.file_name).toLowerCase()))
}

/** Whether RomM can supply what this machine lacks. */
function canDownload(entry: BiosStatus): boolean {
  return ['missing', 'incomplete'].includes(entry.status) && Boolean(rommFileFor(entry) || setFor(entry))
}

function downloadingEntry(entry: BiosStatus): boolean {
  if (busySets.value.has(entry.name)) return true
  const file = rommFileFor(entry)
  return Boolean(file && busyIds.value.has(file.id))
}

function downloadRequired(entry: BiosStatus): void {
  if (setFor(entry)) return void downloadSet(entry)
  const file = rommFileFor(entry)
  if (file) void download(file)
}

watch(() => props.visible, (open) => {
  if (!open) return
  filter.value = ''
  void firmwareQuery.refetch()
  void localQuery.refetch()
})

async function refreshAll(): Promise<void> {
  await Promise.all([
    firmwareQuery.refetch(),
    localQuery.refetch(),
    platformsQuery.refetch(),
    queryClient.invalidateQueries({ queryKey: keys.platforms }),
  ])
}

function withBusy(id: number, value: boolean): void {
  const next = new Set(busyIds.value)
  if (value) next.add(id)
  else next.delete(id)
  busyIds.value = next
}

/**
 * Wait until a queued download has ended. The request only queues it: the file
 * lands later, and what this machine holds is unchanged until then. The
 * downloads store says how it ended, in its own toast.
 */
async function settled(id: string): Promise<void> {
  while (!gone) {
    await downloads.refresh()
    const job = downloads.jobs.value.find((entry) => entry.id === id)
    if (!job || JOB_ENDED.includes(job.status)) return
    await new Promise((resolve) => setTimeout(resolve, JOB_POLL_MS))
  }
}

async function download(file: Firmware): Promise<void> {
  withBusy(file.id, true)
  try {
    const answer = await api.bios(Number(props.platform.id), file.id)
    const queued = (answer?.downloads as InstallJob[] | undefined) || []
    if (!queued.length) toasts.toast(`${file.file_name} is already in this machine's BIOS folder`, 'info')
    await Promise.all(queued.map((job) => settled(job.id)))
    if (!gone) await refreshAll()
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    withBusy(file.id, false)
  }
}

/** The whole set as one download. Playing a game puts it in the emulator. */
async function downloadSet(entry: BiosStatus): Promise<void> {
  busySets.value = new Set(busySets.value).add(entry.name)
  try {
    const answer = await api.biosSet(Number(props.platform.id), entry.name)
    const queued = (answer?.downloads as InstallJob[] | undefined) || []
    if (!queued.length) toasts.toast(`${entry.name} is already in this machine's BIOS folder`, 'info')
    await Promise.all(queued.map((job) => settled(job.id)))
    if (!gone) await refreshAll()
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    const next = new Set(busySets.value)
    next.delete(entry.name)
    busySets.value = next
  }
}

function removeFirmware(file: Firmware): void {
  confirm.require({
    message: `Delete ${file.file_name} from RomM? This removes it from the server's BIOS folder.`,
    header: 'Delete from RomM',
    icon: 'pi pi-exclamation-triangle',
    acceptLabel: 'Delete',
    rejectLabel: 'Cancel',
    acceptClass: 'p-button-danger',
    accept: async () => {
      try {
        await api.deleteFirmware(file.id)
        toasts.toast(`${file.file_name} deleted from RomM`, 'good')
        await refreshAll()
      } catch (error) {
        toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
      }
    },
  })
}

function removeLocal(name: string, inRomm = false): void {
  confirm.require({
    message: inRomm
      ? `Delete ${name} from this machine's BIOS folder? It stays in RomM.`
      : `Delete ${name} from this machine's BIOS folder?`,
    header: 'Remove local BIOS file',
    icon: 'pi pi-exclamation-triangle',
    acceptLabel: 'Delete',
    rejectLabel: 'Cancel',
    acceptClass: 'p-button-danger',
    accept: async () => {
      try {
        await api.deleteLocalBios(Number(props.platform.id), name)
        toasts.toast(`${name} removed from this machine`, 'good')
        await refreshAll()
      } catch (error) {
        toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
      }
    },
  })
}

async function repair(): Promise<void> {
  try {
    const result = await api.repairBios(Number(props.platform.id))
    const copied = Number(result.copied ? (result.copied as unknown[]).length : 0)
    const failed = (result.failed as Array<{ name: string; reason: string }>) || []
    if (copied) toasts.toast(`${copied} BIOS file${copied === 1 ? '' : 's'} put in place`, 'good')
    for (const item of failed) toasts.toast(`${item.name}: ${item.reason}`, 'bad')
    // Android: the emulator keeps BIOS files where only it can write.
    const byHand = result.manual ? ((result.setup as string[] | undefined)?.[0] || '') : ''
    if (byHand) toasts.toast(byHand, 'info', 9000)
    else if (!copied && !failed.length) toasts.toast('Nothing to fix', 'info')
    await refreshAll()
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  }
}

async function upload(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const files = Array.from(input.files || [])
  if (!files.length) return
  uploading.value = true
  try {
    for (const file of files) {
      await api.uploadFirmwareFile(Number(props.platform.id), file)
    }
    toasts.toast(`Uploaded ${files.length} BIOS file${files.length === 1 ? '' : 's'} to RomM`, 'good')
    input.value = ''
    await refreshAll()
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    uploading.value = false
  }
}

function markUploading(name: string, value: boolean): void {
  const next = new Set(uploadingNames.value)
  if (value) next.add(name)
  else next.delete(name)
  uploadingNames.value = next
}

/** Send one file the modal already found in this machine's BIOS folder. */
async function uploadLocal(file: LocalBiosFile): Promise<void> {
  markUploading(file.name, true)
  try {
    await api.uploadLocalFirmware(Number(props.platform.id), file.name)
    toasts.toast(`${file.name} uploaded to RomM`, 'good')
    await refreshAll()
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    markUploading(file.name, false)
  }
}

/** Send a required BIOS file that the scanner found outside the shared BIOS folder. */
async function uploadRequired(entry: BiosStatus): Promise<void> {
  if (!entry.path) return
  markUploading(entry.name, true)
  try {
    await api.uploadLocalFirmware(Number(props.platform.id), entry.name, entry.path)
    toasts.toast(`${entry.name} uploaded to RomM`, 'good')
    await refreshAll()
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    markUploading(entry.name, false)
  }
}
</script>

<template>
  <Dialog
    :visible="visible"
    modal
    :style="{ width: 'min(680px, calc(100vw - 28px))' }"
    :draggable="false"
    @update:visible="emit('update:visible', $event)"
  >
    <template #header>
      <div class="dialog-title name-line">
        <PlatformNameIcon :platform="platform" :size="20" />
        <span>BIOS files · {{ platform.display_name || platform.name || platform.fs_slug }}</span>
      </div>
    </template>
    <div class="bios-manager">
      <div v-if="statuses.length" class="bios-required">
        <h3>What this platform needs</h3>
        <div v-for="entry in statuses" :key="entry.name" class="bios-row">
          <div class="grow">
            <div class="bios-name">{{ entry.name }} <span v-if="entry.region" class="bios-region">{{ regionLabel(entry.region) }}</span></div>
            <div v-if="entry.status === 'invalid'" class="note">{{ entry.actual_size || 0 }} bytes, expected {{ entry.size || 0 }}</div>
            <div v-else-if="(entry.status === 'alias' || entry.status === 'misplaced') && entry.found" class="note">Found {{ entry.found }}</div>
            <div v-else-if="entry.pattern && setFor(entry)" class="note">{{ setFor(entry)!.files.length }} files, {{ fmtBytes(setFor(entry)!.size) }}</div>
          </div>
          <button
            v-if="canDownload(entry)"
            class="btn small"
            type="button"
            :disabled="downloadingEntry(entry)"
            @click="downloadRequired(entry)"
          >
            <AppIcon name="download" /> {{ downloadingEntry(entry) ? 'Downloading…' : 'Download' }}
          </button>
          <span v-else class="chip" :class="entry.status === 'present' ? 'ok' : ''">{{ statusLabel(entry) }}</span>
        </div>
        <button v-if="canRepair" class="btn small" type="button" style="margin-top:8px" @click="repair">
          <AppIcon name="refresh" /> Fix placement
        </button>
      </div>

      <InputText v-model="filter" type="search" placeholder="Filter BIOS files…" />

      <div class="row" style="gap:10px">
        <button class="btn small" type="button" @click="picker?.click()"><AppIcon name="upload" /> Upload a BIOS file to RomM</button>
        <input ref="picker" type="file" multiple class="hidden" @change="upload">
        <span v-if="uploading" class="note"><span class="spinner" /> Uploading…</span>
        <button
          class="icon-btn bios-legend"
          type="button"
          aria-label="What these actions do"
          v-tooltip.left="LEGEND"
        >
          <AppIcon name="info" :size="16" />
        </button>
      </div>

      <section>
        <h3>In RomM · {{ rommRows.length }}<template v-if="rommRows.length !== firmware.length"> of {{ firmware.length }}</template></h3>
        <p v-if="firmwareQuery.isPending.value" class="note">Reading RomM…</p>
        <p v-else-if="!rommRows.length" class="note">{{ firmware.length ? 'No BIOS file matches that filter.' : 'RomM has no BIOS files for this platform yet.' }}</p>
        <div v-for="set in filter.trim() ? [] : sets" :key="set.entry.name" class="bios-row">
          <div class="grow">
            <div class="bios-name">{{ set.entry.name }}</div>
            <div class="note">{{ set.files.length }} files, {{ fmtBytes(set.size) }} · RomM</div>
          </div>
          <span v-if="set.installed" class="chip ok"><AppIcon name="check" :size="12" /> On this machine</span>
          <button v-else class="btn small" type="button" :disabled="busySets.has(set.entry.name)" @click="downloadSet(set.entry)">
            <AppIcon name="download" /> {{ busySets.has(set.entry.name) ? 'Downloading…' : 'Download' }}
          </button>
        </div>
        <div v-for="file in rommFiles.slice(0, LIMIT)" :key="file.id" class="bios-row">
          <div class="grow">
            <div class="bios-name">{{ file.file_name }} <span v-if="file.region" class="bios-region">{{ regionLabel(file.region) }}</span></div>
            <div class="note">{{ fmtBytes(Number(file.file_size_bytes) || 0) }} · RomM</div>
          </div>
          <div class="row">
            <span v-if="file.installed" class="chip ok"><AppIcon name="check" :size="12" /> On this machine</span>
            <button v-if="file.installed" class="btn small ghost" type="button" @click="removeLocal(file.file_name, true)">Remove local</button>
            <button v-else class="btn small" type="button" :disabled="busyIds.has(file.id)" @click="download(file)">
              <AppIcon name="download" /> {{ busyIds.has(file.id) ? 'Downloading…' : 'Download' }}
            </button>
            <button class="btn small danger" type="button" @click="removeFirmware(file)"><AppIcon name="trash" /> Delete</button>
          </div>
        </div>
        <p v-if="rommFiles.length > LIMIT" class="note">{{ rommFiles.length - LIMIT }} more. Type a name in the filter to find one.</p>
      </section>

      <section v-if="statuses.length">
        <h3>Required but not in RomM · {{ missingRows.length }}</h3>
        <Banner v-if="!missingRows.length" tone="ok" compact text="Every required BIOS file is in RomM." />
        <div v-for="entry in missingRows" :key="entry.name" class="bios-row">
          <div class="grow">
            <div class="bios-name">{{ entry.name }} <span v-if="entry.region" class="bios-region">{{ regionLabel(entry.region) }}</span></div>
            <div class="note">
              {{ ['present', 'alias', 'misplaced'].includes(entry.status)
                ? 'On this machine. Upload it so RomM has a copy.'
                : `Missing here too. RomM expects it at ${entry.path || "the emulator's BIOS folder"}.` }}
            </div>
          </div>
          <button
            v-if="['present', 'alias', 'misplaced'].includes(entry.status) && entry.path"
            class="btn small"
            type="button"
            :disabled="uploadingNames.has(entry.name)"
            @click="uploadRequired(entry)"
          >
            <AppIcon name="upload" /> {{ uploadingNames.has(entry.name) ? 'Uploading…' : 'Upload to RomM' }}
          </button>
        </div>
      </section>

      <section>
        <h3>On this machine only · {{ localRows.length }}</h3>
        <p v-if="localQuery.isPending.value" class="note">Reading the BIOS folder…</p>
        <Banner
          v-else-if="!localRows.length"
          tone="ok"
          compact
          :text="`Every BIOS file here is also in RomM${localFolder ? ` in ${localFolder}` : ''}.`"
        />
        <div v-for="file in localRows.slice(0, LIMIT)" :key="file.name" class="bios-row">
          <div class="grow">
            <div class="bios-name">{{ file.name }} <span v-if="file.region" class="bios-region">{{ regionLabel(file.region) }}</span></div>
            <div class="note">{{ fmtBytes(Number(file.size) || 0) }} · this machine</div>
          </div>
          <div class="row">
            <button class="btn small" type="button" :disabled="uploadingNames.has(file.name)" @click="uploadLocal(file)">
              <AppIcon name="upload" /> {{ uploadingNames.has(file.name) ? 'Uploading…' : 'Upload to RomM' }}
            </button>
            <button class="btn small danger" type="button" @click="removeLocal(file.name)"><AppIcon name="trash" /> Delete</button>
          </div>
        </div>
        <p v-if="localRows.length > LIMIT" class="note">{{ localRows.length - LIMIT }} more. Type a name in the filter to find one.</p>
      </section>
    </div>
  </Dialog>
</template>

<style scoped>
.bios-manager { display: grid; gap: 14px; max-height: 70vh; overflow: auto; }
.bios-required { display: grid; gap: 4px; padding: 14px; border: 1px solid var(--line-soft); border-radius: 12px; background: color-mix(in srgb, var(--bg) 35%, transparent); }
.bios-manager h3 { margin: 0; font-size: 13px; font-family: var(--mono); letter-spacing: .08em; text-transform: uppercase; color: var(--muted-2); }
.bios-row { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 9px 0; border-top: 1px solid color-mix(in srgb, var(--text) 6%, transparent); }
.bios-name { font-weight: 600; overflow-wrap: anywhere; }
.bios-region { display: inline-block; margin-left: 8px; padding: 1px 6px; border: 1px solid var(--line-soft); border-radius: 4px; color: var(--muted); font-family: var(--mono); font-size: 11px; font-weight: 500; letter-spacing: .04em; vertical-align: 1px; white-space: nowrap; }
.bios-manager h3 + .bios-banner { margin-top: 7px; }
/* The legend is the trailing paragraph, moved into a hover: the icon is the
   only thing left on the row, so it sits hard right of the actions. */
.bios-legend { margin-left: auto; }
</style>