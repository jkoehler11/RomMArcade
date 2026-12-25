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
import AppIcon from '@/components/ui/AppIcon.vue'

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
        <span class="search-field">
        <AppIcon name="search" :size="18" class="search-glyph" aria-hidden="true" />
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
        </span>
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
.search-field { position: relative; flex: 1 1 auto; min-width: 0; display: flex; }
/* The magnifier is the phone sheet's; the desktop dialog keeps its plain field. */
.search-glyph { display: none; }
.search-close {
  flex: 0 0 44px; width: 44px; height: 44px; border-radius: 6px; cursor: pointer;
  border: 1px solid var(--line); background: transparent; color: inherit;
  font-size: 1rem; line-height: 1;
}
.search-input {
  width: 100%; padding: 0.6rem 0.75rem; border-radius: 6px; font-size: 1rem;
  border: 1px solid var(--line); background: var(--panel, var(--bg)); color: inherit;
}
.search-skeleton { margin: 0; padding: 0.75rem; color: var(--muted); }
</style>

<style>
/* A phone-sized window, upright or on its side, gets a full-screen search
   sheet: it starts below the status bar and ends above the gesture bar, with the field at the top and the
   results scrolling under it.  The centred desktop dialog floated mid-screen
   there, over a dimmed page.  Unscoped because PrimeVue teleports the dialog
   to <body>, outside this component's scope id. */
@media (max-width: 699px), (max-height: 499px) {
  .p-dialog.search-modal {
    position: fixed;
    /* On its side a phone has the camera cutout and the buttons left and right. */
    inset: env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left);
    margin: 0;
    width: auto;
    max-width: none;
    height: var(--app-height);
    max-height: var(--app-height);
    border: 0;
    border-radius: 0;
    box-shadow: none;
    background: var(--bg, var(--bg));
  }
  .p-dialog.search-modal .p-dialog-content {
    height: 100%;
    max-height: none;
    padding: 12px 16px 16px;
    border-radius: 0;
    overflow-y: auto;
    background: transparent;
  }
  /* PrimeVue's fade ends on its own see-through colour and keeps it, and only
     !important outranks an animation. The page showed beside the cutout. */
  .p-dialog-mask:has(.search-modal) { background: var(--bg, var(--bg)) !important; }
  .search-modal .search-shell { gap: 14px; }
  .search-modal .search-head {
    position: sticky; top: -12px; z-index: 1;
    margin: -12px -16px 0; padding: 12px 16px;
    background: var(--bg, var(--bg));
    border-bottom: 1px solid var(--line, color-mix(in srgb, var(--text) 10%, transparent));
  }
  .search-modal .search-glyph {
    display: block; position: absolute; left: 14px; top: 50%;
    transform: translateY(-50%); color: var(--muted, var(--muted)); pointer-events: none;
  }
  .search-modal .search-input {
    height: 46px; padding: 0 14px 0 42px; border-radius: 12px; font-size: 16px;
    border: 1px solid var(--line-strong, color-mix(in srgb, var(--text) 16%, transparent));
    background: var(--panel, var(--panel));
  }
  .search-modal .search-input:focus { outline: none; border-color: var(--cyan, var(--cyan)); box-shadow: 0 0 0 3px color-mix(in srgb, var(--cyan) 14%, transparent); }
  .search-modal .search-close {
    flex: 0 0 auto; width: 44px; height: 44px; border: 0; border-radius: 12px;
    background: var(--panel-2, var(--panel-2)); color: var(--muted, var(--muted)); font-size: 18px;
  }
  .search-modal .search-skeleton,
  .search-modal .search-hint { padding: 4px 2px; font-size: 14px; color: var(--muted, var(--muted)); }
}
</style>
