<script setup lang="ts">
/**
 * Big Picture's themes: the ones on this machine, and the ones that can be got.
 * A press puts a theme on, so that the choice is seen at once, on this screen too.
 */
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { api } from '@/api/client'
import type { StoreTheme, ThemeEntry } from '@/api/types'
import AppIcon from '@/components/ui/AppIcon.vue'
import { fmtBytes } from '@/lib/format'
import { fileUrl, isColor, resolveTheme } from './theme'

const props = defineProps<{
  /** The theme Big Picture has on; empty for the built-in one. */
  worn: string
  tabKeys: [string, string]
  /** Put a theme on and keep it; answers whether that worked. */
  wear: (entry: ThemeEntry | null) => Promise<boolean>
  say: (problem: string) => void
}>()
const emit = defineEmits<{ close: [] }>()

type Tab = 'mine' | 'store'
interface Row {
  id: string
  name: string
  author: string
  about: string
  colors: Record<string, string>
  preview: string
  /** Why it can't be put on. */
  error: string
  state: StoreTheme['state']
  /** The store put it here, so it can be taken away again. */
  removable: boolean
  size: number
}

const mine = useQuery({ queryKey: ['themes'], queryFn: () => api.themes(), staleTime: 0 })
const tab = ref<Tab>('mine')
const store = useQuery({ queryKey: ['theme-store'], queryFn: () => api.themeStore(), staleTime: 0, retry: false, enabled: computed(() => tab.value === 'store') })
const entries = computed(() => mine.data.value?.themes ?? [])
const plain = (value: unknown): string => (typeof value === 'string' ? value : '')

const rows = computed<Row[]>(() => {
  if (tab.value === 'store') {
    return (store.data.value?.themes ?? []).map((one) => ({
      id: one.id, name: one.name, author: one.author, about: one.description, error: '',
      colors: resolveTheme({ id: one.id, manifest: { colors: one.colors }, files: [], error: '' }).colors,
      preview: one.preview ? `/api/theme-store/${encodeURIComponent(one.id)}/preview` : '',
      state: one.state, removable: one.state === 'installed' || one.state === 'update', size: one.size,
    }))
  }
  const own = resolveTheme()
  return [
    { id: '', name: own.name, author: '', about: 'Comes with RomMArcade.', colors: own.colors, preview: '', error: '', state: 'installed', removable: false, size: 0 },
    ...entries.value.map((entry): Row => {
      const theme = resolveTheme(entry)
      return {
        id: entry.id, name: entry.error ? entry.id : theme.name, author: theme.author, about: plain(entry.manifest.description),
        colors: theme.colors, preview: fileUrl(theme, plain(entry.manifest.preview)), error: entry.error,
        state: 'installed', removable: Boolean(entry.store), size: 0,
      }
    }),
  ]
})
const picked = ref<Record<Tab, string>>({ mine: props.worn, store: '' })
const current = computed(() => rows.value.find((row) => row.id === picked.value[tab.value]) ?? rows.value[0])
const loading = computed(() => (tab.value === 'mine' ? mine.isPending.value : store.isPending.value))
const failed = computed(() => {
  const query = tab.value === 'mine' ? mine : store
  if (!query.isError.value) return ''
  if (tab.value === 'mine') return 'Your own themes didn\'t load. The built-in one still works.'
  return said(query.error.value)
})
const said = (error: unknown): string => (error instanceof Error ? error.message : String(error))

/** The id something is being done to; one thing at a time. */
const busy = ref('')
const working = ref(false)

const worn = (row: Row): boolean => row.id === props.worn && row.state === 'installed'
const label = computed(() => {
  const row = current.value
  if (!row) return ''
  if (working.value && busy.value === row.id) return 'Working…'
  if (row.state === '') return 'Get and use'
  if (row.state === 'update') return 'Update and use'
  return worn(row) ? 'In use' : 'Use this theme'
})
function badge(row: Row): string {
  if (working.value && busy.value === row.id) return 'Working…'
  if (row.error) return 'Broken'
  if (row.id === props.worn && row.state !== 'taken') return row.state === 'update' ? 'Update' : 'In use'
  return tab.value === 'mine' || !row.state ? '' : row.state === 'update' ? 'Update' : row.state === 'taken' ? '' : 'Yours'
}

async function work(id: string, job: () => Promise<void>): Promise<void> {
  if (working.value) return
  working.value = true
  busy.value = id
  try {
    await job()
  } catch (error) {
    props.say(said(error))
  } finally {
    working.value = false
  }
}

/** A on a theme: get it if it isn't here, and put it on. */
function use(row: Row | undefined): void {
  if (!row || worn(row)) return
  if (row.error) return props.say(`${row.name} can't be used. ${row.error}`)
  if (row.state === 'taken') return props.say(`You already have a theme folder called ${row.id}. Rename it to get this one.`)
  void work(row.id, async () => {
    if (row.state !== 'installed') {
      await api.themeInstall(row.id)
      await Promise.all([mine.refetch(), store.refetch()])
    }
    const entry = entries.value.find((one) => one.id === row.id)
    if (row.id && !entry) throw new Error(`${row.name} isn't on this machine any more. Get it from the store again.`)
    // The screen changes, which says it.
    await props.wear(row.id ? entry! : null)
  })
}

function remove(row: Row): void {
  void work(row.id, async () => {
    // Off first: a page can't wear what isn't there.
    if (row.id === props.worn && !(await props.wear(null))) return
    await api.themeRemove(row.id)
    await Promise.all([mine.refetch(), tab.value === 'store' ? store.refetch() : undefined])
    await nextTick()
    focusRow()
  })
}

// ---------------------------------------------------------------- the ring ---
const root = ref<HTMLElement | null>(null)
const all = (inside: string): HTMLElement[] => Array.from(root.value?.querySelectorAll<HTMLElement>(inside) ?? [])
function put(element: HTMLElement | undefined): void {
  element?.focus({ preventScroll: true })
  element?.scrollIntoView?.({ block: 'nearest' })
}
function focusRow(): void {
  const list = all('.bp-theme-row')
  put(list.find((row) => row.dataset.themeId === current.value?.id) ?? list[0] ?? all('.bp-theme-retry')[0] ?? all('[role=tab][aria-selected=true]')[0])
}
onMounted(focusRow)
// The list comes after the screen, and takes the ring from the tab that asked for it.
watch([() => rows.value.length, failed], () => {
  const at = document.activeElement
  if (!root.value?.contains(at) || at?.matches('[role=tab], .bp-theme-retry')) focusRow()
}, { flush: 'post' })

function show(which: Tab): void {
  if (tab.value === which) return
  tab.value = which
  void nextTick(focusRow)
}
/** Up and down go through the themes; right is what can be done with one. */
function move(direction: 'up' | 'down' | 'left' | 'right'): void {
  const at = document.activeElement as HTMLElement
  const list = all('.bp-theme-row')
  const actions = all('.bp-theme-actions button:not([aria-disabled=true])')
  const step = direction === 'up' || direction === 'left' ? -1 : 1
  const index = list.indexOf(at)
  if (index >= 0) {
    if (direction === 'right') put(actions[0])
    else if (direction !== 'left') put(list[index + step] ?? (step < 0 ? all('[role=tab][aria-selected=true]')[0] : undefined))
    return
  }
  const action = actions.indexOf(at)
  if (action >= 0) {
    if (direction === 'left' && action === 0) focusRow()
    else put(actions[action + step])
    return
  }
  if (at?.matches('[role=tab]') && direction !== 'down' && direction !== 'up') {
    show(direction === 'left' ? 'mine' : 'store')
    void nextTick(() => put(all('[role=tab][aria-selected=true]')[0]))
    return
  }
  focusRow()
}
const turn = (): void => show(tab.value === 'mine' ? 'store' : 'mine')
defineExpose({ move, turn })
</script>

<template>
  <section ref="root" class="bp-themes" role="dialog" aria-modal="true" aria-label="Themes">
    <header class="bp-pad-head">
      <h2>Themes</h2>
      <div class="bp-tabs" role="tablist" aria-label="Themes">
        <kbd v-if="tabKeys[0]" class="keycap" aria-hidden="true">{{ tabKeys[0] }}</kbd>
        <button v-for="one in (['mine', 'store'] as const)" :key="one" class="bp-tab" type="button" role="tab" :data-tab="one" :aria-selected="tab === one" @click="show(one)">
          {{ one === 'mine' ? 'Yours' : 'Store' }}
        </button>
        <kbd v-if="tabKeys[1]" class="keycap" aria-hidden="true">{{ tabKeys[1] }}</kbd>
      </div>
      <button type="button" class="btn small ghost" @click="emit('close')">Close</button>
    </header>

    <div v-if="failed || loading || !current" class="bp-theme-empty">
      <p v-if="failed">{{ failed }}</p>
      <p v-else-if="loading">{{ tab === 'store' ? 'Asking the theme store…' : 'Reading your themes…' }}</p>
      <p v-else>The theme store has no themes for this version.</p>
      <button v-if="failed" class="btn bp-theme-retry" type="button" @click="tab === 'mine' ? mine.refetch() : store.refetch()">Try again</button>
    </div>
    <div v-if="current && (tab === 'mine' || !failed)" class="bp-theme-body">
      <div class="bp-theme-list" role="group" :aria-label="tab === 'mine' ? 'Your themes' : 'Themes in the store'">
        <button
          v-for="row in rows"
          :key="row.id"
          class="bp-theme-row"
          :class="{ on: row.id === current.id }"
          type="button"
          :data-theme-id="row.id"
          @focus="picked[tab] = row.id"
          @click="use(row)"
        >
          <span class="n">{{ row.name }}</span>
          <span v-if="badge(row)" class="h">{{ badge(row) }}</span>
        </button>
      </div>
      <article class="bp-theme-about">
        <div class="bp-theme-picture" :style="{ background: current.colors.background }">
          <img v-if="current.preview" :key="current.preview" :src="current.preview" alt="">
          <!-- No picture of its own: its colors, laid out as Big Picture is. -->
          <svg v-else viewBox="0 0 320 180" aria-hidden="true">
            <g v-for="(color, at) in [current.colors].filter((c) => isColor(String(c.accent)))" :key="at">
              <rect x="128" y="34" width="64" height="44" rx="8" :fill="color.panel" :stroke="color.muted" />
              <circle cx="176" cy="56" r="7" :fill="color.accent2" /><rect x="138" y="50" width="20" height="12" rx="3" :fill="color.accent" />
              <rect x="96" y="96" width="128" height="14" rx="4" :fill="color.text" /><rect x="126" y="118" width="68" height="6" rx="3" :fill="color.muted" />
              <path d="M40 150H280" :stroke="color.muted" stroke-width="1" /><circle cx="160" cy="150" r="5" :fill="color.accent" />
              <circle v-for="x in [80, 120, 200, 240]" :key="x" :cx="x" cy="150" r="2.5" :fill="color.muted" />
            </g>
          </svg>
        </div>
        <h3>{{ current.name }}</h3>
        <p class="bp-theme-facts">{{ [current.author && `By ${current.author}`, tab === 'store' && fmtBytes(current.size)].filter(Boolean).join(' · ') }}</p>
        <p v-if="current.error || current.about">{{ current.error || current.about }}</p>
        <div class="bp-theme-actions">
          <button class="btn" type="button" data-act="use" :aria-disabled="worn(current)" @click="use(current)">
            <AppIcon :name="current.state === 'installed' || current.state === 'taken' ? 'check' : 'download'" :size="20" /> {{ label }}
          </button>
          <button v-if="current.removable" class="btn ghost" type="button" data-act="remove" @click="remove(current)">
            <AppIcon name="trash" :size="20" /> Remove
          </button>
        </div>
      </article>
    </div>
  </section>
</template>
