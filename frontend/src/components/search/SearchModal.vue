<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import Dialog from 'primevue/dialog'
import { request } from '@/api/client'
import {
  createSearchRunner,
  DEBOUNCE_MS,
  MIN_QUERY,
  SKELETON_DELAY_MS,
  type SearchCause,
  type SearchFetcher,
  type SearchHit,
  type SearchResponse,
} from '@/lib/search'
import { settingsTarget } from '@/lib/searchCopy'
import { registerEscape } from '@/composables/useEscapeStack'
import { hitKey, rowId } from '@/lib/searchSelection'
import SearchResults from '@/components/search/SearchResults.vue'

/**
 * The shell: one input, one request, one panel.
 *
 * Open with Cmd/Ctrl+K anywhere (never toggles closed while open).  Opening
 * pushes one history entry so the browser's Back closes the panel instead of
 * navigating underneath it; Esc closes the same way, with a guard so the two
 * cannot both run.
 *
 * The list is a single tab stop: `aria-activedescendant` follows the highlight,
 * and `→` moves real focus into the active row's action.  While a request is
 * out the previous body stays and the panel is `aria-busy`; a panel-wide
 * skeleton appears only after 150 ms, because a 40-60 ms build is two frames.
 */
const props = withDefaults(defineProps<{
  visible: boolean
  seed?: string
  /** Tests inject a fetcher; the app uses the local service. */
  fetcher?: SearchFetcher
}>(), { seed: '', fetcher: undefined })

const emit = defineEmits<{ 'update:visible': [value: boolean] }>()

const router = useRouter()
const text = ref('')
const input = ref<HTMLInputElement | null>(null)
const body = ref<SearchResponse | null>(null)
const busy = ref(false)
const skeleton = ref(false)
const activeKey = ref('')

const defaultFetcher: SearchFetcher = (query, signal) => request<SearchResponse>(
  `/api/search?q=${encodeURIComponent(query)}&limit=5`,
  { signal },
)

const runner = createSearchRunner((query, signal) => (props.fetcher ?? defaultFetcher)(query, signal))

let debounceTimer = 0
let skeletonTimer = 0
let historyPushed = false
let closingByBack = false
let lastFocus: HTMLElement | null = null

const targets = computed(() => {
  const rows = body.value?.groups.flatMap((group) => group.items) ?? []
  return rows
})

const activeId = computed(() => {
  if (activeKey.value === 'banner') return 'search-banner-row'
  const hit = targets.value.find((item) => hitKey(item) === activeKey.value)
  return hit ? rowId(hit) : undefined
})

function open(): void {
  if (props.visible) return
  emit('update:visible', true)
}
function close(): void {
  emit('update:visible', false)
}

function onVisible(value: boolean): void {
  if (value) {
    text.value = props.seed || ''
    void nextTick(() => input.value?.focus())
  }
}

function schedule(): void {
  window.clearTimeout(debounceTimer)
  debounceTimer = window.setTimeout(() => { void run() }, DEBOUNCE_MS)
}

async function run(): Promise<void> {
  const query = text.value.trim()
  if (!query) {
    runner.cancel()
    body.value = null
    activeKey.value = ''
    return
  }
  if (query.length < MIN_QUERY) {
    // Nothing is asked, so nothing may fail: recents render, and no request is
    // made for a keystroke that cannot answer.
    runner.cancel()
    body.value = null
    activeKey.value = ''
    busy.value = false
    skeleton.value = false
    return
  }
  busy.value = true
  window.clearTimeout(skeletonTimer)
  if (!body.value) {
    skeletonTimer = window.setTimeout(() => { skeleton.value = busy.value }, SKELETON_DELAY_MS)
  }
  try {
    const result = await runner.run(query)
    if (result) {
      body.value = result
      skeleton.value = false
      // Keep the highlight on the same game if it survived.
      const rows = result.groups.flatMap((group) => group.items)
      if (activeKey.value && !rows.some((hit) => hitKey(hit) === activeKey.value)) activeKey.value = ''
      if (!activeKey.value && rows.length) activeKey.value = hitKey(rows[0]!)
    }
  } finally {
    busy.value = false
    window.clearTimeout(skeletonTimer)
  }
}

function first(): void {
  if (targets.value.length) activeKey.value = hitKey(targets.value[0]!)
}

function last(): void {
  if (targets.value.length) activeKey.value = hitKey(targets.value[targets.value.length - 1]!)
}

function move(delta: number): void {
  const rows = targets.value
  if (!rows.length) return
  const current = rows.findIndex((hit) => hitKey(hit) === activeKey.value)
  const index = Math.min(Math.max((current < 0 ? -1 : current) + delta, 0), rows.length - 1)
  activeKey.value = hitKey(rows[index]!)
  void nextTick(() => document.getElementById(activeId.value ?? '')?.scrollIntoView({ block: 'nearest' }))
}

function focusAction(): void {
  const id = activeId.value
  if (!id) return
  const row = document.getElementById(id)
  const action = row?.querySelector<HTMLElement>('button, a')
  action?.focus()
}

function onSettings(cause?: SearchCause): void {
  // The destination belongs to the cause: our switch and our folder are on
  // Emulators, a rejected token and an unparseable address are on Settings.
  close()
  void router.push(settingsTarget(cause).route)
}

function activate(hit: SearchHit): void {
  close()
  void router.push(hit.route)
}

function onEnter(): void {
  if (activeKey.value === 'banner') { focusAction(); return }
  const hit = targets.value.find((item) => hitKey(item) === activeKey.value)
  if (hit) activate(hit)
}

function onKeydown(event: KeyboardEvent): void {
  switch (event.key) {
    case 'ArrowDown':
      event.preventDefault(); move(1); break
    case 'ArrowUp':
      event.preventDefault(); move(-1); break
    case 'Home':
      event.preventDefault(); first(); break
    case 'End':
      event.preventDefault(); last(); break
    case 'ArrowRight':
      event.preventDefault(); focusAction(); break
    case 'Enter':
      event.preventDefault(); onEnter(); break
    // Escape is not handled here: the overlay stack owns it, so the panel
    // cannot close when a layer above it owns the key (#247).
    default:
  }
}

function retry(): void {
  void run()
}

function escape(): void {
  if (!props.visible) return
  closingByBack = true
  close()
  if (historyPushed) {
    historyPushed = false
    window.history.back()
  }
}

function onPopState(): void {
  if (closingByBack) { closingByBack = false; return }
  if (props.visible) close()
}

function onGlobalKey(event: KeyboardEvent): void {
  if (event.key.toLowerCase() !== 'k' || !(event.metaKey || event.ctrlKey)) return
  event.preventDefault()
  if (props.visible) { input.value?.focus(); return }
  open()
}

watch(text, schedule)
let dropEscape: (() => void) | null = null

watch(() => props.visible, (visible) => {
  if (visible) {
    dropEscape = registerEscape(() => escape())
    // Where focus goes back to; Escape must not leave it on a removed node.
    lastFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
    onVisible(true)
    if (!historyPushed) {
      window.history.pushState({ rommarcadeSearch: true }, '')
      historyPushed = true
    }
  } else {
    dropEscape?.()
    dropEscape = null
    runner.cancel()
    skeleton.value = false
    lastFocus?.focus({ preventScroll: true })
    lastFocus = null
  }
}, { immediate: true })
watch(() => props.seed, (seed) => { if (props.visible && seed) text.value = seed })

onMounted(() => {
  window.addEventListener('keydown', onGlobalKey)
  window.addEventListener('popstate', onPopState)
})

onBeforeUnmount(() => {
  dropEscape?.()
  window.removeEventListener('keydown', onGlobalKey)
  window.removeEventListener('popstate', onPopState)
  window.clearTimeout(debounceTimer)
  window.clearTimeout(skeletonTimer)
})
</script>

<template>
  <Dialog
    v-if="visible"
    :visible="visible"
    :close-on-escape="false"
    modal
    :draggable="false"
    :show-header="false"
    :closable="false"
    class="search-modal"
    @update:visible="(value: boolean) => emit('update:visible', value)"
  >
    <div class="search-shell">
      <div class="search-head">
        <input
          ref="input"
          v-model="text"
          type="text"
          class="search-input"
          placeholder="Search games, soundtracks, saves, BIOS, installs"
          autocomplete="off"
          spellcheck="false"
          role="combobox"
          aria-expanded="true"
          aria-label="Search the library"
          :aria-activedescendant="activeId"
          @keydown="onKeydown"
        >
        <button
          type="button"
          class="search-close"
          aria-label="Close search"
          @click="escape"
        >✕</button>
      </div>
      <p v-if="skeleton" class="search-skeleton">Searching…</p>
      <SearchResults
        v-else
        :body="body"
        :busy="busy"
        :active-key="activeKey"
        @select="activeKey = $event"
        @activate="activate"
        @retry="retry"
        @settings="onSettings"
      />
    </div>
  </Dialog>
</template>

<style scoped>
.search-shell { display: flex; flex-direction: column; gap: 0.5rem; min-height: 120px; min-width: 0; }
.search-head { display: flex; align-items: center; gap: 0.5rem; }
.search-close {
  flex: 0 0 44px; width: 44px; height: 44px; border-radius: 6px; cursor: pointer;
  border: 1px solid var(--line, #22303d); background: transparent; color: inherit;
  font-size: 1rem; line-height: 1;
}
.search-input {
  width: 100%; padding: 0.6rem 0.75rem; border-radius: 6px; font-size: 1rem;
  border: 1px solid var(--line, #22303d); background: var(--panel, #0b1220); color: inherit;
}
.search-skeleton { margin: 0; padding: 0.75rem; color: var(--muted, #93a7b8); }
</style>

<style>
/* The sheet is full-bleed on a phone-sized window: a centred desktop dialog
   measured 390 px wide at x = -15 on a 360 px screen, which is a panel wider
   than the thing it sits on.  Unscoped because PrimeVue teleports the dialog
   to <body>, outside this component's scope id. */
@media (max-width: 400px) {
  .p-dialog.search-modal {
    position: fixed;
    inset: 0;
    margin: 0;
    width: 100vw;
    max-width: 100vw;
    max-height: 100dvh;
    border-radius: 0;
  }
  .p-dialog.search-modal .p-dialog-content {
    border-radius: 0;
    max-height: 100dvh;
    overflow-y: auto;
  }
}
</style>
