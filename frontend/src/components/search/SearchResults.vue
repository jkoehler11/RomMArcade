<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { SEARCH_TYPES, type SearchCause, type SearchHit, type SearchResponse, type SearchType } from '@/lib/search'
import { bannerFor, capabilityNotice, settingsTarget, TYPE_LABELS } from '@/lib/searchCopy'
import { hitKey, rowId } from '@/lib/searchSelection'

/**
 * The results panel: one body, one grid, one live region.
 *
 * Precedence (ux §2b): a short query shows recents and never a failure banner —
 * under the floor no request was sent, so a banner would describe something the
 * user's typing did not do. A failure banner comes before results; a partial
 * banner sits above the rows it explains; a capability the server lacks sits in
 * its group header instead of shouting above working rows. Counts render only
 * when they are totals: `null` prints no number at all, `0` prints zero.
 *
 * The live region is permanently mounted, outside the grid (changes inside a
 * container the grid marks `aria-busy` are not announced), and its text is
 * injected. It owns every state change — failure, no matches, counts — so
 * nothing is announced twice and a zero-hit answer is not silent.
 */
const props = withDefaults(defineProps<{
  body: SearchResponse | null
  /** A request is out; keep the previous body and say so rather than blanking. */
  busy?: boolean
  recent?: string[]
  activeKey?: string
  /** The types the person asked for; a filter bar narrows this. */
  selectedTypes?: SearchType[]
  /** Force the phone layout; the default reads the viewport. */
  narrow?: boolean
}>(), { busy: false, recent: () => [], activeKey: '', selectedTypes: () => [...SEARCH_TYPES], narrow: undefined })

const emit = defineEmits<{
  activate: [hit: SearchHit]
  select: [key: string]
  retry: []
  settings: [cause?: SearchCause]
  pick: [query: string]
}>()

const shortQuery = computed(() => !props.body || props.body.reason === 'query too short')

const rows = computed<SearchHit[]>(() => props.body?.groups.flatMap((group) => group.items) ?? [])

const banner = computed(() => (shortQuery.value
  ? null
  : bannerFor(props.body, { hasRows: rows.value.length > 0, selectedTypes: props.selectedTypes })))

const noMatches = computed(() => Boolean(
  props.body && props.body.reason === '' && props.body.total === 0 && !banner.value,
))

const mediaNarrow = ref(false)
const narrow = computed(() => props.narrow ?? mediaNarrow.value)
let media: MediaQueryList | null = null
const onMedia = (event: MediaQueryListEvent): void => { mediaNarrow.value = event.matches }

onMounted(() => {
  media = window.matchMedia('(max-width: 399px)')
  mediaNarrow.value = media.matches
  media.addEventListener('change', onMedia)
})
onBeforeUnmount(() => media?.removeEventListener('change', onMedia))

const capabilityTypes = computed(() => new Set(
  (Object.keys(props.body?.unavailable ?? {}) as SearchType[])
    .filter((type) => props.body?.unavailable[type] === 'unavailable'),
))

const SHORT: Record<SearchType, string> = {
  game: 'Games', soundtrack: 'Tracks', save: 'Saves', state: 'States', bios: 'BIOS', install: 'Installed',
}

/**
 * On a phone the chips repeat the headers a scroll above and most of them say
 * `0`; the footer's job there is "what kinds matched", so it is non-zero types
 * only, at most three, capabilities excluded (their header carries the fact).
 */
const footerChips = computed<string[]>(() => {
  const rows = countRows.value
  if (!narrow.value) return rows.map((row) => (row.count === null ? row.label : `${row.label} ${row.count}`))
  const nonZero = rows.filter((row) => typeof row.count === 'number' && row.count > 0 && !capabilityTypes.value.has(row.type))
  const shown = nonZero.slice(0, 3)
  const rest = nonZero.length - shown.length
  return [
    ...shown.map((row) => `${SHORT[row.type] ?? row.label} ${row.count}`),
    ...(rest > 0 ? [`+${rest}`] : []),
  ]
})

const unavailableSummary = computed(() => {
  if (!banner.value) return ''
  const down = new Set([...Object.keys(props.body?.unavailable ?? {}), ...Object.keys(props.body?.partial ?? {})])
  return `${down.size} of ${props.selectedTypes.length} types unavailable`
})

const countRows = computed(() => {
  const body = props.body
  if (!body) return []
  return (Object.keys(body.counts) as SearchType[]).map((type) => ({
    type,
    label: TYPE_LABELS[type],
    // `undefined` = not requested, `null` = asked and could not be totalled.
    count: body.counts[type] ?? null,
  }))
})

/** Groups in the wire's own order, with a header kept for a missing capability. */
const displayGroups = computed(() => {
  const body = props.body
  if (!body) return []
  const present = new Map(body.groups.map((group) => [group.type, group]))
  const capabilities = new Set(
    (Object.keys(body.unavailable) as SearchType[]).filter((type) => body.unavailable[type] === 'unavailable'),
  )
  return props.selectedTypes.map((type) => {
    const group = present.get(type)
    if (group) return { ...group, notice: '' }
    // With no rows there is no list to hang a header on: the banner is the
    // whole panel, and a capability line under it would double-speak.
    if (capabilities.has(type) && rows.value.length) {
      return { type, count: null, items: [] as SearchHit[], notice: capabilityNotice(type) }
    }
    return null
  }).filter((group): group is { type: SearchType; count: number | null; items: SearchHit[]; notice: string } => group !== null)
})

function labelFor(type: SearchType): string {
  return TYPE_LABELS[type] ?? type
}

function manualHref(hit: SearchHit): string {
  return (hit.fields.find((field) => field.label === 'Manual' && field.href)?.href) ?? ''
}

const announcementSource = computed(() => {
  if (shortQuery.value) return ''
  if (banner.value) return banner.value.sentence
  if (noMatches.value) return `No matches for ${props.body?.query ?? ''}.`
  const spoken = Object.entries(props.body?.counts ?? {})
    .filter(([, count]) => typeof count === 'number' && count > 0)
    .map(([type, count]) => `${count} ${TYPE_LABELS[type as SearchType]?.toLowerCase() ?? type}`)
  return spoken.join(', ')
})

const spoken = ref('')
let announceTimer = 0

watch(announcementSource, (text) => {
  window.clearTimeout(announceTimer)
  announceTimer = window.setTimeout(() => { spoken.value = text }, 250)
}, { immediate: true })

onBeforeUnmount(() => window.clearTimeout(announceTimer))

function activate(hit: SearchHit): void {
  emit('activate', hit)
}
</script>

<template>
  <section class="search-panel" :aria-busy="busy ? 'true' : undefined">
    <ol v-if="shortQuery" class="search-recent">
      <li v-if="!recent.length" class="search-hint">Type at least two characters.</li>
      <li v-for="query in recent" :key="query">
        <button type="button" class="recent-item" tabindex="-1" @click="emit('pick', query)">
          {{ query }}
        </button>
      </li>
    </ol>

    <p v-else-if="noMatches" class="search-empty">No matches for "{{ body?.query }}".</p>

    <div
      v-if="!shortQuery && (rows.length || banner)"
      class="search-grid"
      role="grid"
      aria-label="Search results"
    >
      <!-- The banner is a row, not a container: with no hits it is the only row,
           so the walk still has a target and `→` reaches its action. It is not
           openable — Enter focuses the action, there is nothing to navigate to. -->
      <div
        v-if="banner"
        id="search-banner-row"
        class="search-banner-row"
        role="row"
        :aria-selected="activeKey === 'banner'"
        :class="{ 'is-active': activeKey === 'banner' }"
      >
        <div class="search-banner" :class="`is-${banner.kind}`" role="gridcell">
          <span>{{ banner.sentence }}</span>
          <span v-if="banner.detail" class="search-banner-detail">{{ banner.detail }}</span>
          <button
            v-if="banner.action === 'retry'"
            type="button"
            class="banner-action primary"
            tabindex="-1"
            @click="emit('retry')"
          >↻ Retry</button>
          <button
            v-else-if="banner.action === 'settings'"
            type="button"
            class="banner-action"
            tabindex="-1"
            @click="emit('settings', banner.cause)"
          >{{ settingsTarget(banner.cause).label }}</button>
        </div>
      </div>

      <div
        v-for="group in displayGroups"
        :key="group.type"
        class="search-rowgroup"
        role="rowgroup"
        :aria-label="labelFor(group.type)"
      >
        <div class="search-group-head" role="row">
          <div class="search-group-label" role="columnheader">
            {{ labelFor(group.type) }}
            <span v-if="group.notice" class="search-group-note">not available on this server</span>
            <span v-else-if="group.count !== null" class="search-group-count">{{ group.count }}</span>
          </div>
        </div>

        <div v-if="group.notice" class="search-capability" role="row">
          <div class="search-capability-text" role="gridcell">{{ group.notice }}</div>
        </div>

        <div
          v-for="hit in group.items"
          :id="rowId(hit)"
          :key="hitKey(hit)"
          class="search-row"
          role="row"
          :aria-selected="hitKey(hit) === activeKey"
          :class="{ 'is-active': hitKey(hit) === activeKey }"
          @click="emit('select', hitKey(hit))"
          @dblclick="activate(hit)"
        >
          <div class="search-cell-main" role="gridcell">
            <span class="search-title">{{ hit.title }}</span>
            <span class="search-subtitle">{{ hit.subtitle }}</span>
          </div>
          <div class="search-cell-actions" role="gridcell">
            <a
              v-if="manualHref(hit)"
              class="search-action"
              :href="manualHref(hit)"
              target="_blank"
              rel="noopener"
              tabindex="-1"
              @click.stop
            >Manual · PDF</a>
            <button
              type="button"
              class="search-action primary"
              tabindex="-1"
              @click.stop="activate(hit)"
            >Open</button>
          </div>
        </div>
      </div>
    </div>

    <footer v-if="body && !shortQuery && (countRows.length || banner)" class="search-footer">
      <span v-if="narrow && unavailableSummary" class="search-counts-line">{{ unavailableSummary }}</span>
      <span v-else-if="narrow" class="search-counts-line">
        <template v-for="(chip, index) in footerChips" :key="chip">
          <span v-if="index" class="count-sep"> · </span>{{ chip }}
        </template>
      </span>
      <ul v-else-if="countRows.length" class="search-counts">
        <li
          v-for="row in countRows"
          :key="row.type"
          :aria-label="row.count === null ? `${row.label}, count unavailable` : `${row.label}: ${row.count}`"
        >
          <span class="count-label">{{ row.label }}</span>
          <span v-if="row.count !== null" class="count-value">{{ row.count }}</span>
        </li>
      </ul>
      <span v-if="busy" class="search-busy">Searching…</span>
    </footer>

    <p class="sr-only" role="status" aria-live="polite">{{ spoken }}</p>
  </section>
</template>

<style scoped>
.search-panel { display: flex; flex-direction: column; gap: 0.5rem; min-width: 0; }
.search-banner-row { display: block; }
.search-banner {
  display: flex; align-items: center; gap: 0.75rem; flex-wrap: wrap;
  border-radius: 6px; padding: 0.5rem 0.75rem;
  color: var(--text, #e8f1f8); font-size: 0.85rem;
}
.search-banner.is-all, .search-banner.is-some {
  background: color-mix(in srgb, var(--danger, #ff7a59) 12%, var(--panel, #0b1220));
}
.search-banner.is-partial {
  background: color-mix(in srgb, var(--warn, #ffc857) 14%, var(--panel, #0b1220));
}
.search-banner.is-capability {
  background: color-mix(in srgb, var(--muted, #93a7b8) 12%, var(--panel, #0b1220));
}
.search-banner-detail { width: 100%; font-size: 0.78rem; color: var(--muted, #93a7b8); }
.search-group-note {
  margin-left: 0.4rem; text-transform: none; letter-spacing: 0; font-style: italic;
}
.search-capability { padding: 0 0.5rem 0.35rem; }
.search-capability-text { font-size: 0.8rem; color: var(--muted, #93a7b8); }
.search-rowgroup { display: contents; }
.search-group-head { padding: 0.35rem 0.5rem 0.15rem; }
.search-group-label {
  font-size: 0.7rem; letter-spacing: 0.08em; text-transform: uppercase;
  color: var(--muted, #93a7b8);
}
.search-group-count { margin-left: 0.4rem; }
.search-row {
  display: grid; grid-template-columns: minmax(0, 1fr) auto;
  gap: 0.5rem; align-items: center; padding: 0.4rem 0.5rem;
  border-radius: 6px; cursor: default;
}
.search-row.is-active { background: color-mix(in srgb, var(--accent, #34f2e8) 14%, transparent); }
.search-cell-main { display: flex; flex-direction: column; min-width: 0; }
.search-title {
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical;
  overflow: hidden; font-size: 0.9rem;
}
.search-subtitle {
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  font-size: 0.75rem; color: var(--muted, #93a7b8);
}
.search-cell-actions { display: flex; gap: 0.5rem; flex-wrap: wrap; }
.search-action {
  padding: 0.2rem 0.5rem; border-radius: 4px; font-size: 0.75rem;
  border: 1px solid color-mix(in srgb, var(--accent, #34f2e8) 50%, transparent);
  background: transparent; color: inherit; text-decoration: none;
}
.search-action.primary {
  border-color: transparent; background: var(--accent, #34f2e8); color: #04141a;
}
.search-footer { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 0.5rem 1rem; font-size: 0.75rem; min-width: 0; }
.search-counts { display: flex; flex-wrap: wrap; gap: 0.25rem 0.75rem; list-style: none; margin: 0; padding: 0; min-width: 0; }
.count-value { margin-left: 0.25rem; color: var(--text, #e8f1f8); }
.count-label { color: var(--muted, #93a7b8); }
.search-counts-line { min-width: 0; overflow-wrap: anywhere; color: var(--muted, #93a7b8); }
.search-recent { list-style: none; margin: 0; padding: 0; }
.recent-item { background: none; border: 0; color: inherit; padding: 0.25rem 0; }
.search-hint, .search-empty { margin: 0; color: var(--muted, #93a7b8); font-size: 0.85rem; }
.sr-only {
  position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
  overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; border: 0;
}
</style>
