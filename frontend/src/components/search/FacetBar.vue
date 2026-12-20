<script setup lang="ts">
import { computed, ref } from 'vue'
import MultiSelect from 'primevue/multiselect'
import { FACET_LABELS, FACET_NAMES, TOGGLES, type Chosen, type FacetName, type Facets } from '@/lib/facets'

/**
 * The filters above a list of games, each with how many games a value would
 * show.  A list is sent once, when it closes, however many values were ticked.
 */
const props = defineProps<{ facets: Facets, modelValue: Chosen }>()
const emit = defineEmits<{ 'update:modelValue': [value: Chosen] }>()

const FILTER_FROM = 12

/** The ticks of the list that is open. */
const draft = ref<{ name: FacetName, values: string[] } | null>(null)

const lists = computed(() => FACET_NAMES
  .filter((name) => !TOGGLES.includes(name))
  .map((name) => {
    const rows = props.facets[name]?.values ?? []
    const picked = props.modelValue[name] ?? []
    return {
      name,
      label: FACET_LABELS[name],
      count: rows.length,
      picked,
      more: Boolean(props.facets[name]?.more),
      options: rows.map((row) => ({
        value: row.value,
        label: row.count === null ? row.label : `${row.label} · ${row.count}`,
      })),
    }
  })
  // One value for everything narrows nothing.
  .filter((list) => list.count > 1 || list.picked.length))

const toggles = computed(() => TOGGLES.map((name) => {
  const on = Boolean(props.modelValue[name]?.length)
  return { name, on, label: FACET_LABELS[name], count: props.facets[name]?.values[0]?.count }
}).filter((toggle) => toggle.on || toggle.count))

const any = computed(() => Object.values(props.modelValue).some((values) => values.length))

function send(name: FacetName, values: string[]): void {
  const next = { ...props.modelValue }
  delete next[name]
  if (values.length) next[name] = values
  emit('update:modelValue', next)
}

function open(name: FacetName): void {
  draft.value = { name, values: [...(props.modelValue[name] ?? [])] }
}

function tick(name: FacetName, values: string[]): void {
  if (draft.value?.name === name) draft.value.values = values
  else send(name, values)
}

function close(name: FacetName): void {
  const values = draft.value?.name === name ? draft.value.values : null
  draft.value = null
  const before = props.modelValue[name] ?? []
  if (!values || (values.length === before.length && values.every((value) => before.includes(value)))) return
  send(name, values)
}
</script>

<template>
  <div v-if="lists.length || toggles.length" class="facet-bar" role="group" aria-label="Filter the games">
    <MultiSelect
      v-for="list in lists"
      :key="list.name"
      class="facet"
      :class="{ 'is-on': list.picked.length }"
      :model-value="draft?.name === list.name ? draft.values : list.picked"
      :options="list.options"
      option-label="label"
      option-value="value"
      :placeholder="list.label"
      :aria-label="list.picked.length ? `${list.label}, ${list.picked.length} chosen` : list.label"
      :max-selected-labels="0"
      :selected-items-label="`${list.label} · {0}`"
      :show-toggle-all="false"
      :filter="list.count > FILTER_FROM"
      :filter-placeholder="`Find a ${list.label.toLowerCase()}`"
      @show="open(list.name)"
      @update:model-value="tick(list.name, $event)"
      @hide="close(list.name)"
    >
      <template v-if="list.more" #footer>
        <p class="facet-more">Only the largest are listed.</p>
      </template>
    </MultiSelect>
    <button
      v-for="toggle in toggles"
      :key="toggle.name"
      type="button"
      class="btn small facet-toggle"
      :class="{ ghost: !toggle.on }"
      :aria-pressed="toggle.on"
      @click="send(toggle.name, toggle.on ? [] : ['1'])"
    >{{ toggle.label }}<template v-if="typeof toggle.count === 'number'"> · {{ toggle.count }}</template></button>
    <button v-if="any" type="button" class="btn small ghost" @click="emit('update:modelValue', {})">Clear all</button>
  </div>
</template>

<style scoped>
.facet-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 2px 0 14px; }
.facet-bar > * { flex: 0 0 auto; }
/* One row that scrolls: more would push the games off a phone. */
@media (max-width: 700px) {
  .facet-bar { flex-wrap: nowrap; overflow-x: auto; padding-bottom: 10px; }
}
.facet.is-on { border-color: var(--cyan, #34f2e8); }
.facet-more { margin: 0; padding: 8px 12px; color: var(--muted); font-size: 0.8rem; }
</style>
