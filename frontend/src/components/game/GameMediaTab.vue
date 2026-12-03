<script setup lang="ts">
import { computed, defineAsyncComponent, ref } from 'vue'
import { useEventListener } from '@vueuse/core'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { useConfirm } from 'primevue/useconfirm'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'
import { api, ApiError } from '@/api/client'
import { keys } from '@/api/keys'
import type { MediaItem, RomDetail } from '@/api/types'
import { useToasts } from '@/composables/useToasts'
import { fmtBytes } from '@/lib/format'
import AppIcon from '../ui/AppIcon.vue'
// pdf.js is a megabyte of parser; only a user who opens a PDF should pay for it.
const PdfViewer = defineAsyncComponent(() => import('./PdfViewer.vue'))
import TextViewer from './TextViewer.vue'

const props = defineProps<{ rom: RomDetail; initialPane?: string }>()
const confirm = useConfirm()
const toasts = useToasts()
const queryClient = useQueryClient()

const PANES = [
  { id: 'manual', label: 'Manual' },
  { id: 'walkthrough', label: 'Walkthrough' },
  { id: 'screenshots', label: 'Screenshots' },
] as const

const pane = ref(props.initialPane && PANES.some((entry) => entry.id === props.initialPane) ? props.initialPane : 'manual')
const manualPick = ref('')
const walkPick = ref('')
const busy = ref('')
const gamefaqs = ref('')
const picker = ref<HTMLInputElement | null>(null)
const shotPicker = ref<HTMLInputElement | null>(null)

const mediaQuery = useQuery({
  queryKey: computed(() => keys.romMedia(props.rom.id)),
  queryFn: () => api.romMedia(props.rom.id),
  staleTime: 30_000,
})

const media = computed(() => mediaQuery.data.value?.media)
const manualItems = computed<MediaItem[]>(() => media.value?.manual?.items || [])
const walkthroughs = computed<MediaItem[]>(() => media.value?.walkthroughs || [])
const screenshots = computed(() => media.value?.screenshots)

interface Shot {
  key: string
  url: string
  label: string
  id: number
  mine: boolean
}

// One gallery over both lists: a screenshot is a thing to look at, and the
// scrape/users split is only how RomM stores it.
const shotList = computed<Shot[]>(() => {
  const scraped = (screenshots.value?.scraped || []).map((shot, index) => ({
    key: `scrape-${index}-${shot.url}`,
    url: shot.url,
    label: shot.path || shot.url,
    id: 0,
    mine: false,
  }))
  const user = (screenshots.value?.user || []).map((shot) => ({
    key: `user-${shot.id}`,
    url: shot.url,
    label: shot.file_name || '',
    id: Number(shot.id),
    mine: true,
  }))
  return [...scraped, ...user]
})
const shotIndex = ref(-1)
const shotOpen = computed({
  get: () => shotIndex.value >= 0,
  set: (open: boolean) => {
    if (!open) shotIndex.value = -1
  },
})
const currentShot = computed<Shot | null>(() => shotList.value[shotIndex.value] || null)

function openShot(index: number): void {
  shotIndex.value = index
}

function stepShot(delta: number): void {
  const count = shotList.value.length
  if (count < 1) return
  shotIndex.value = (shotIndex.value + delta + count) % count
}

// Gallery keys while it is open, and only then: a left arrow on the page is
// still the browser's or the router's.
useEventListener(window, 'keydown', (event: KeyboardEvent) => {
  if (shotIndex.value < 0) return
  if (event.key === 'ArrowRight') {
    event.preventDefault()
    stepShot(1)
  } else if (event.key === 'ArrowLeft') {
    event.preventDefault()
    stepShot(-1)
  } else if (event.key === 'Escape') {
    shotIndex.value = -1
  }
})

const manualItem = computed(() => manualItems.value.find((item) => item.id === manualPick.value) || manualItems.value[0] || null)
const walkItem = computed(() => walkthroughs.value.find((item) => item.id === walkPick.value) || walkthroughs.value[0] || null)

const KIND_LABEL: Record<string, string> = { pdf: 'PDF', md: 'Markdown', text: 'Text', image: 'Image' }

async function refresh(): Promise<void> {
  await queryClient.invalidateQueries({ queryKey: keys.romMedia(props.rom.id) })
  await queryClient.invalidateQueries({ queryKey: keys.rom(props.rom.id) })
}

async function act(key: string, run: () => Promise<unknown>, message = ''): Promise<void> {
  busy.value = key
  try {
    await run()
    if (message) toasts.toast(message, 'good')
    await refresh()
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    busy.value = ''
  }
}

async function base64(file: File): Promise<string> {
  const buffer = await file.arrayBuffer()
  const bytes = new Uint8Array(buffer)
  let binary = ''
  for (let offset = 0; offset < bytes.length; offset += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000))
  }
  return btoa(binary)
}

async function upload(event: Event, category: string): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  const content = await base64(file)
  await act('upload', () => api.uploadRomDoc(props.rom.id, category, file.name, content), `${file.name} uploaded`)
}

async function removeDoc(item: MediaItem, category: string): Promise<void> {
  confirm.require({
    message: `Remove ${item.file_name} from RomM? The file is deleted from the server's ${category} list.`,
    header: 'Delete document',
    icon: 'pi pi-exclamation-triangle',
    acceptLabel: 'Delete',
    rejectLabel: 'Cancel',
    acceptClass: 'p-button-danger',
    accept: async () => {
      try {
        if (item.scraped && category === 'manual') await api.deleteManual(props.rom.id)
        else if (item.file_id) await api.deleteRomDoc(props.rom.id, category, item.file_id)
        toasts.toast('Document removed', 'good')
        manualPick.value = ''
        walkPick.value = ''
        await refresh()
      } catch (error) {
        toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
      }
    },
  })
}

async function addGamefaqs(): Promise<void> {
  if (!gamefaqs.value.trim()) return
  await act('gamefaqs', () => api.addGamefaqs(props.rom.id, gamefaqs.value.trim()), 'Walkthrough added')
  gamefaqs.value = ''
}

async function uploadShot(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  const content = await base64(file)
  await act('shot', () => api.uploadRomScreenshot(props.rom.id, file.name, content), `${file.name} uploaded`)
}

function removeShot(id: number): void {
  confirm.require({
    message: 'Remove this screenshot from RomM?',
    header: 'Delete screenshot',
    icon: 'pi pi-exclamation-triangle',
    acceptLabel: 'Delete',
    rejectLabel: 'Cancel',
    acceptClass: 'p-button-danger',
    accept: async () => {
      // The gallery is showing the list this removes from; close it rather
      // than leave the index pointing at a picture that no longer exists.
      shotIndex.value = -1
      await act(`shot-${id}`, () => api.deleteRomScreenshot(props.rom.id, id), 'Screenshot deleted')
    },
  })
}

function chooseDoc(item: MediaItem): void {
  if (pane.value === 'manual') manualPick.value = String(item.id)
  else walkPick.value = String(item.id)
}

const currentDoc = computed(() => (pane.value === 'manual' ? manualItem.value : walkItem.value))
</script>

<template>
  <div class="media-section">
    <p v-if="mediaQuery.isPending.value" class="note">Reading manuals, walkthroughs and screenshots…</p>
    <p v-else-if="mediaQuery.isError.value" class="note">Media could not be read from RomM.</p>
    <template v-else>
      <div class="chip-row">
        <button v-for="entry in PANES" :key="entry.id" class="chip-btn" :class="{ active: pane === entry.id }" type="button" @click="pane = entry.id">
          {{ entry.label }}
        </button>
      </div>

      <div v-if="pane === 'screenshots'" class="media-pane">
        <div class="media-actions">
          <button class="btn small" type="button" @click="shotPicker?.click()"><AppIcon name="upload" /> Upload screenshot</button>
          <input ref="shotPicker" type="file" accept="image/*" class="hidden" @change="uploadShot">
        </div>
        <h3 class="section-title small">Scraped · {{ screenshots?.scraped?.length || 0 }}</h3>
        <div v-if="screenshots?.scraped?.length" class="shot-grid">
          <button
            v-for="(shot, index) in screenshots.scraped"
            :key="shot.url"
            class="shot-open"
            type="button"
            :title="`Open screenshot ${index + 1}`"
            @click="openShot(index)"
          >
            <img :src="shot.url" alt="" loading="lazy">
          </button>
        </div>
        <p v-else class="note">RomM has no scraped screenshots for this game.</p>
        <h3 class="section-title small">Yours · {{ screenshots?.user?.length || 0 }}</h3>
        <div v-if="screenshots?.user?.length" class="shot-grid">
          <div v-for="(shot, index) in screenshots.user" :key="shot.id" class="shot-tile">
            <button
              class="shot-open"
              type="button"
              :title="`Open ${shot.file_name || 'screenshot'}`"
              @click="openShot((screenshots?.scraped?.length || 0) + index)"
            >
              <img :src="shot.url" alt="" loading="lazy">
            </button>
            <button class="icon-btn danger" type="button" title="Delete screenshot" @click="removeShot(shot.id)"><AppIcon name="trash" :size="13" /></button>
          </div>
        </div>
        <p v-else class="note">No screenshots of your own yet.</p>
      </div>

      <div v-else class="media-pane">
        <div class="media-actions">
          <button class="btn small" type="button" @click="picker?.click()"><AppIcon name="upload" /> Upload {{ pane === 'manual' ? 'manual' : 'walkthrough' }}</button>
          <input ref="picker" type="file" accept=".pdf,.md,.txt,.png,.jpg,.jpeg,.webp" class="hidden" @change="(event) => upload(event, pane)">
          <button
            v-if="pane === 'manual' && media?.manual?.can_redownload"
            class="btn small"
            type="button"
            :disabled="busy === 'redownload'"
            @click="act('redownload', () => api.redownloadManual(props.rom.id), 'Manual downloaded again')"
          >
            <AppIcon name="refresh" /> Redownload
          </button>
        </div>

        <div v-if="pane === 'walkthrough'" class="row" style="gap:8px;margin:10px 0">
          <InputText v-model="gamefaqs" placeholder="GameFAQs walkthrough URL" style="flex:1" />
          <button class="btn small" type="button" :disabled="busy === 'gamefaqs' || !gamefaqs.trim()" @click="addGamefaqs">
            Add from GameFAQs
          </button>
        </div>

        <div v-if="(pane === 'manual' ? manualItems : walkthroughs).length" class="media-layout">
          <div class="media-list">
            <button
              v-for="item in (pane === 'manual' ? manualItems : walkthroughs)"
              :key="item.id"
              class="media-doc"
              :class="{ active: currentDoc?.id === item.id }"
              type="button"
              @click="chooseDoc(item)"
            >
              <span class="doc-kind">{{ KIND_LABEL[item.kind] || 'File' }}</span>
              <span class="doc-name">{{ item.label || item.file_name }}</span>
              <span class="doc-size">{{ fmtBytes(item.size) }}</span>
            </button>
          </div>
          <div class="media-view">
            <div class="media-view-head">
              <b>{{ currentDoc?.label || currentDoc?.file_name }}</b>
              <button v-if="currentDoc" class="icon-btn danger" type="button" title="Delete this document" @click="removeDoc(currentDoc, pane)">
                <AppIcon name="trash" :size="14" />
              </button>
            </div>
            <PdfViewer v-if="currentDoc?.kind === 'pdf'" :url="currentDoc.url" :title="currentDoc.file_name" />
            <TextViewer v-else-if="currentDoc && (currentDoc.kind === 'md' || currentDoc.kind === 'text')" :url="currentDoc.url" />
            <div v-else-if="currentDoc?.kind === 'image'" class="doc-image"><img :src="currentDoc.url" :alt="currentDoc.label"></div>
            <div v-else-if="currentDoc" class="doc-fail">
              <p>This file type cannot be shown inside RomMArcade.</p>
              <a class="btn small" :href="currentDoc.url" target="_blank" rel="noopener">Open the file</a>
            </div>
          </div>
        </div>
        <p v-else class="note">
          RomM has no {{ pane === 'manual' ? 'manual' : 'walkthrough' }} for this game. Upload one, or
          {{ pane === 'manual' ? 'let RomM scrape it.' : 'add a GameFAQs link above.' }}
        </p>
      </div>
    </template>

    <!-- Screenshots open here, in a gallery: an <a target="_blank"> sends the
         desktop shell to the system browser, which leaves the app entirely. -->
    <Dialog
      v-model:visible="shotOpen"
      modal
      :header="`Screenshots · ${rom.name}`"
      :style="{ width: 'min(1200px, calc(100vw - 24px))' }"
      :draggable="false"
    >
      <div v-if="currentShot" class="shot-gallery">
        <div class="shot-gallery-stage">
          <button
            v-if="shotList.length > 1"
            class="shot-nav prev"
            type="button"
            aria-label="Previous screenshot"
            @click="stepShot(-1)"
          >
            <AppIcon name="prev" :size="20" />
          </button>
          <img class="shot-gallery-image" :src="currentShot.url" :alt="currentShot.label || 'Screenshot'">
          <button
            v-if="shotList.length > 1"
            class="shot-nav next"
            type="button"
            aria-label="Next screenshot"
            @click="stepShot(1)"
          >
            <AppIcon name="next" :size="20" />
          </button>
        </div>
        <div class="shot-gallery-bar">
          <span class="shot-gallery-count">{{ shotIndex + 1 }} / {{ shotList.length }}</span>
          <span class="shot-gallery-name">{{ currentShot.mine ? currentShot.label : 'Scraped screenshot' }}</span>
          <span class="grow" />
          <button
            v-if="currentShot.mine"
            class="btn small danger"
            type="button"
            @click="removeShot(currentShot.id)"
          >
            <AppIcon name="trash" :size="13" /> Delete
          </button>
        </div>
      </div>
    </Dialog>
  </div>
</template>

<style scoped>
.media-pane { margin-top: 14px; }
.media-actions { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 12px; }
.media-layout { display: grid; grid-template-columns: minmax(200px, 280px) minmax(0, 1fr); gap: 16px; align-items: start; }
.media-list { display: grid; gap: 5px; }
.media-doc { display: grid; grid-template-columns: auto minmax(0,1fr) auto; gap: 8px; align-items: center; padding: 8px 10px; border: 1px solid var(--line-soft); border-radius: 9px; background: rgba(10,13,24,.35); color: var(--text); text-align: left; cursor: pointer; }
.media-doc.active { border-color: rgba(57,230,255,.4); background: rgba(57,230,255,.06); }
.doc-kind { font-family: var(--mono); font-size: 10.5px; color: var(--muted-2); }
.doc-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.doc-size { font-family: var(--mono); font-size: 10.5px; color: var(--muted-2); }
.media-view { min-width: 0; }
.media-view-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }
.shot-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 10px; margin-bottom: 16px; }
.shot-open { display: block; width: 100%; padding: 0; border: 0; background: none; cursor: zoom-in; border-radius: 8px; }
.shot-open:focus-visible { outline: 2px solid var(--accent, #39e6ff); outline-offset: 2px; }
.shot-grid img { width: 100%; aspect-ratio: 4/3; object-fit: cover; border-radius: 8px; border: 1px solid var(--line); }
.shot-tile { position: relative; }
.shot-tile .icon-btn { position: absolute; top: 5px; right: 5px; background: rgba(7,9,16,.8); border-radius: 7px; }
.shot-gallery { display: grid; gap: 10px; }
.shot-gallery-stage { position: relative; display: flex; align-items: center; justify-content: center; min-height: 240px; padding: 6px; border: 1px solid var(--line-soft); border-radius: 12px; background: rgba(4,6,12,.6); }
.shot-gallery-image { display: block; max-width: 100%; max-height: 70vh; object-fit: contain; border-radius: 8px; }
.shot-nav { position: absolute; top: 50%; display: grid; place-items: center; width: 40px; height: 40px; margin-top: -20px; border: 1px solid var(--line); border-radius: 999px; background: rgba(7,9,16,.82); color: var(--text); cursor: pointer; }
.shot-nav:hover { border-color: rgba(57,230,255,.5); color: var(--accent, #39e6ff); }
.shot-nav.prev { left: 10px; }
.shot-nav.next { right: 10px; }
.shot-gallery-bar { display: flex; align-items: center; gap: 10px; }
.shot-gallery-count { font-family: var(--mono); font-size: 11.5px; color: var(--muted-2); }
.shot-gallery-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--muted); font-size: 12.5px; }
.doc-image img { max-width: 100%; border-radius: 10px; }
@media (max-width: 760px) { .media-layout { grid-template-columns: 1fr; } }
</style>
