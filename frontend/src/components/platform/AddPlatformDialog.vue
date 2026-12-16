<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import { api, ApiError } from '@/api/client'
import type { Platform, SupportedPlatform } from '@/api/types'
import { useStatusStore } from '@/composables/useStatus'
import { toast } from '@/composables/useToasts'
import AppIcon from '../ui/AppIcon.vue'
import PlatformNameIcon from '../ui/PlatformNameIcon.vue'

const props = defineProps<{ visible: boolean }>()
const emit = defineEmits<{ 'update:visible': [visible: boolean]; added: [platform: Platform] }>()

const status = useStatusStore()
const mode = ref<'supported' | 'custom'>('supported')
const choices = ref<SupportedPlatform[]>([])
const loading = ref(false)
const busy = ref(false)
const selected = ref('')
const slug = ref('')
const customName = ref('')
const error = ref('')

const SLUG_RE = /^[a-z0-9]+(?:-[a-z0-9]+)*$/

// The picker's own filter is the way to narrow the list: search the slug and
// name as well as the label, so a person can type "psx" or "Sony".
const FILTER_FIELDS = ['display_name', 'name', 'fs_slug']

const groups = computed(() => {
  const byFamily = new Map<string, SupportedPlatform[]>()
  for (const platform of choices.value) {
    const family = platform.family_name || 'Other'
    const rows = byFamily.get(family) || []
    rows.push(platform)
    byFamily.set(family, rows)
  }
  return [...byFamily.entries()]
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([label, items]) => ({ label, items }))
})

const duplicate = computed(() => {
  const value = slug.value.trim().toLowerCase()
  if (!value) return false
  return platformChoices.value.some((platform) =>
    [platform.fs_slug, platform.slug].some((key) => String(key || '').toLowerCase() === value),
  )
})

// The duplicate check needs every platform on this server, not only the ones
// RomM still offers to add.
const platformChoices = ref<Platform[]>([])

const slugValid = computed(() => SLUG_RE.test(slug.value.trim()))
const customShown = computed(() =>
  customName.value.trim() || slug.value.trim().split('-').filter(Boolean)
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1)).join(' '),
)

const canSubmit = computed(() => {
  if (busy.value) return false
  if (mode.value === 'custom') return slugValid.value && !duplicate.value
  return Boolean(selected.value)
})

const hint = computed(() => {
  if (mode.value === 'supported') {
    if (loading.value) return "Reading RomM's platform list…"
    if (!choices.value.length) return 'RomM has no supported platforms left to add. Use Custom platform for a folder it does not know.'
    return `${choices.value.length} supported platform${choices.value.length === 1 ? '' : 's'} available.`
  }
  if (!slug.value.trim()) return 'Lowercase letters, numbers and dashes. RomM has no metadata or emulator support for a custom platform.'
  if (duplicate.value) return 'RomM already has a platform with that folder name. Pick another.'
  if (!slugValid.value) return 'Use lowercase letters, numbers and dashes, like my-homebrew-console.'
  return `RomM will show it as "${customShown.value}". A custom platform has no metadata or emulator support.`
})

const hintTone = computed(() => {
  if (mode.value === 'supported') return ''
  if (!slug.value.trim()) return ''
  return duplicate.value || !slugValid.value ? 'bad' : 'good'
})

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const [supported, all] = await Promise.all([
      api.supportedPlatforms(),
      api.platforms({ all: true }),
    ])
    choices.value = (supported.platforms || []).filter((platform) => platform && platform.fs_slug)
    platformChoices.value = all.platforms || []
  } catch (err) {
    choices.value = []
    if (err instanceof ApiError && err.status === 403) {
      error.value = 'This client token needs platforms.read to list RomM\u2019s platforms.'
    } else {
      error.value = err instanceof Error ? err.message : 'The platform list could not be read.'
    }
  } finally {
    loading.value = false
  }
}

watch(() => props.visible, (open) => {
  if (!open) return
  mode.value = 'supported'
  selected.value = ''
  slug.value = ''
  customName.value = ''
  error.value = ''
  void load()
})

async function submit(): Promise<void> {
  if (!canSubmit.value) return
  busy.value = true
  error.value = ''
  const payload = mode.value === 'supported'
    ? { fs_slug: selected.value }
    : { fs_slug: slug.value.trim(), custom_name: customName.value.trim() || undefined }
  try {
    const result = await api.addPlatform(payload)
    const platform = result.platform || ({ slug: payload.fs_slug } as Platform)
    const label = platform.display_name || platform.name || payload.fs_slug
    emit('update:visible', false)
    toast(`${label} added. Upload its first game.`, 'good', 5000)
    emit('added', platform)
  } catch (err) {
    error.value = err instanceof Error ? err.message : 'That platform could not be added.'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <Dialog
    :visible="visible"
    modal
    header="Add platform"
    :style="{ width: 'min(560px, calc(100vw - 28px))' }"
    :draggable="false"
    @update:visible="emit('update:visible', $event)"
  >
    <div class="add-platform-sheet">
      <p class="note">
        RomM can create a folder for a system your library does not have yet. A supported platform
        gets metadata and emulator support; a custom folder is recognised but has neither.
      </p>

      <div class="chip-row platform-source" role="group" aria-label="Platform source">
        <button class="chip-btn" :class="{ active: mode === 'supported' }" type="button" :aria-pressed="mode === 'supported'" @click="mode = 'supported'">
          Supported platform
        </button>
        <button class="chip-btn" :class="{ active: mode === 'custom' }" type="button" :aria-pressed="mode === 'custom'" @click="mode = 'custom'">
          Custom platform
        </button>
      </div>

      <div v-if="mode === 'supported'" class="platform-pane">
        <div class="field">
          <label for="addPlatformSelect">Platform</label>
          <Select
            v-model="selected"
            input-id="addPlatformSelect"
            :options="groups"
            option-group-label="label"
            option-group-children="items"
            option-label="display_name"
            option-value="fs_slug"
            :placeholder="loading ? 'Reading platforms…' : choices.length ? 'Choose a platform…' : 'No supported platform left'"
            :disabled="loading || !choices.length"
            filter
            :filter-fields="FILTER_FIELDS"
            filter-placeholder="Type to narrow the list"
          >
            <template #value="{ value }">
              <span class="name-line">
                <PlatformNameIcon :slug="value" :size="18" />
                <span>{{ choices.find((platform) => platform.fs_slug === value)?.display_name
                  || choices.find((platform) => platform.fs_slug === value)?.name
                  || value }}</span>
              </span>
            </template>
            <template #option="{ option }">
              <span class="name-line">
                <PlatformNameIcon :platform="option" :size="18" />
                <span>{{ option.display_name || option.name || option.slug }}</span>
              </span>
            </template>
          </Select>
          <p class="hint" :class="error ? 'bad' : ''">{{ hint }}</p>
        </div>
      </div>

      <div v-else class="platform-pane">
        <div class="field">
          <label for="addPlatformSlug">Folder name</label>
          <InputText id="addPlatformSlug" v-model="slug" placeholder="my-homebrew-console" maxlength="100" autocomplete="off" spellcheck="false" />
          <p class="hint" :class="hintTone">{{ hint }}</p>
        </div>
        <div class="field">
          <label for="addPlatformName">Display name (optional)</label>
          <InputText id="addPlatformName" v-model="customName" placeholder="My Homebrew Console" maxlength="400" />
          <p class="hint">Leave it blank to use the folder name as the title.</p>
        </div>
      </div>

      <p v-if="error" class="hint bad">{{ error }}</p>

      <div class="row end" style="margin-top:16px">
        <button class="btn ghost" type="button" @click="emit('update:visible', false)">Cancel</button>
        <button class="btn primary" type="button" :disabled="!canSubmit" @click="submit">
          <span v-if="busy" class="spinner" />
          <AppIcon v-else name="plus" />
          {{ busy ? 'Adding…' : 'Add platform' }}
        </button>
      </div>
    </div>
  </Dialog>
</template>