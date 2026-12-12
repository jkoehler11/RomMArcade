<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { SearchHit, SearchResponse, SearchType } from '@/lib/search'
import { bannerFor, TYPE_LABELS, typeList } from '@/lib/searchCopy'
import { hitKey, rowId } from '@/lib/searchSelection'

/**
 * The results panel: one body, one grid, one live region.
 *
 * Precedence (ux §2b): a short query shows recents and never a failure banner —
 * under the floor no request was sent, so a banner would describe something the
 * user's typing did not do. A failure banner comes before results; a partial
 * banner sits above the rows it explains. Counts render only when they are
 * totals: `null` prints no number at all, `0` prints zero.
 *
 * The live region is permanently mounted and its text injected, because a
 * status region created together with its content is not reliably announced.
 * Announcements coalesce: six keystrokes must not read out three sets of
 * already-stale counts.
 */
const props = withDefaults(defineProps<{
  body: SearchResponse | null
  /** A request is out; keep the previous body and say so rather than blanking. */
  busy?: boolean
  recent?: string[]
  activeKey?: string
}>(), { busy: false, recent: () => [], activeKey: '' })

const emit = defineEmits<{
  activate: [hit: SearchHit]
  select: [key: string]
  retry: []
  settings: []
  pick: [query: string]
}>()

const shortQuery = computed(() => !props.body || props.body.reason === 'query too short')

const banner = computed(() => (shortQuery.value ? null : bannerFor(props.body)))

const rows = computed<SearchHit[]>(() => props.body?.groups.flatMap((group) => group.items) ?? [])

const noMatches = computed(() => Boolean(
  props.body && props.body.reason === '' && props.body.total === 0 && !banner.value,
))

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

function labelFor(type: SearchType): string {
  return TYPE_LABELS[type] ?? type
}

function manualHref(hit: SearchHit): string {
  return (hit.fields.find((field) => field.label === 'Manual' && field.href)?.href) ?? ''
}

const announcementSource = computed(() => {
  if (shortQuery.value) return ''
  if (banner.value) return banner.value.sentence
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
    <p v-if="banner" class="search-banner" :class="`is-${banner.kind}`" role="alert">
      <span>{{ banner.sentence }}</span>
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
        @click="emit('settings')"
      >Server settings</button>
    </p>

    <ol v-if="shortQuery" class="search-recent">
      <li v-if="!recent.length" class="search-hint">Type at least two characters.</li>
      <li v-for="query in recent" :key="query">
        <button type="button" class="recent-item" tabindex="-1" @click="emit('pick', query)">
          {{ query }}
        </button>
      </li>
    </ol>

    <p v-else-if="noMatches" class="search-empty">No matches for “{{ body?.query }}”.</p>

    <div v-if="!shortQuery && rows.length" class="search-grid" role="grid" aria-label="Search results">
      <div
        v-for="group in body?.groups ?? []"
        :key="group.type"
        class="search-rowgroup"
        role="rowgroup"
        :aria-label="labelFor(group.type)"
      >
        <div class="search-group-head" role="row">
          <div class="search-group-label" role="columnheader">
            {{ labelFor(group.type) }}
            <span v-if="group.count !== null" class="search-group-count">{{ group.count }}</span>
          </div>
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

    <footer v-if="body && !shortQuery && countRows.length" class="search-footer">
      <ul class="search-counts">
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
.search-panel { display: flex; flex-direction: column; gap: 0.5rem; }
.search-banner {
  display: flex; align-items: center; gap: 0.75rem; flex-wrap: wrap;
  margin: 0; padding: 0.5rem 0.75rem; border-radius: 6px;
  background: color-mix(in srgb, var(--danger, #ff7a59) 12%, var(--panel, #0b1220));
  color: var(--text, #e8f1f8); font-size: 0.85rem;
}
.search-banner.is-partial {
  background: color-mix(in srgb, var(--warn, #ffc857) 14%, var(--panel, #0b1220));
}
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
.search-row.is-active { background: color-mix(in srgb, var(--accent, #39e6ff) 14%, transparent); }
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
  border: 1px solid color-mix(in srgb, var(--accent, #39e6ff) 50%, transparent);
  background: transparent; color: inherit; text-decoration: none;
}
.search-action.primary {
  border-color: transparent; background: var(--accent, #39e6ff); color: #06121a;
}
.search-footer { display: flex; justify-content: space-between; gap: 1rem; font-size: 0.75rem; }
.search-counts { display: flex; gap: 0.75rem; list-style: none; margin: 0; padding: 0; }
.count-value { margin-left: 0.25rem; color: var(--text, #e8f1f8); }
.count-label { color: var(--muted, #93a7b8); }
.search-recent { list-style: none; margin: 0; padding: 0; }
.recent-item { background: none; border: 0; color: inherit; padding: 0.25rem 0; }
.search-hint, .search-empty { margin: 0; color: var(--muted, #93a7b8); font-size: 0.85rem; }
.sr-only {
  position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
  overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; border: 0;
}
</style>
