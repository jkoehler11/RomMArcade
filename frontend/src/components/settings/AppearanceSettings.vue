<script setup lang="ts">
/** How the app itself looks: the themes here, and the ones the store has. */
import { computed, ref } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { api } from '@/api/client'
import type { StoreTheme, ThemeEntry } from '@/api/types'
import AppIcon from '@/components/ui/AppIcon.vue'
import ThemePicture from '@/components/settings/ThemePicture.vue'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { applyAppTheme, resolveAppTheme, type AppTheme } from '@/lib/appTheme'
import { fmtBytes } from '@/lib/format'

interface Card {
  id: string
  theme: AppTheme
  about: string
  error: string
  state: StoreTheme['state']
  removable: boolean
  size: number
}

const status = useStatusStore()
const toasts = useToasts()
const mine = useQuery({ queryKey: ['themes'], queryFn: () => api.themes(), staleTime: 0 })
const store = useQuery({ queryKey: ['theme-store'], queryFn: () => api.themeStore(), staleTime: 0, retry: false })

const picked = computed(() => String(status.config.value?.ui?.app_theme || ''))
const folder = computed(() => mine.data.value?.folder || '')
const entries = computed(() => mine.data.value?.themes ?? [])
const offers = computed(() => store.data.value?.themes ?? [])
const said = (error: unknown): string => (error instanceof Error ? error.message : String(error))
const plain = (value: unknown): string => (typeof value === 'string' ? value : '')

const here = computed<Card[]>(() => [
  { id: '', theme: resolveAppTheme(), about: 'Comes with RomMArcade.', error: '', state: 'installed', removable: false, size: 0 },
  ...entries.value.map((entry): Card => {
    const newer = entry.store && offers.value.some((one) => one.id === entry.id && one.state === 'update')
    const theme = resolveAppTheme(entry)
    return {
      id: entry.id, theme: entry.error ? { ...theme, name: entry.id } : theme, about: plain(entry.manifest.description),
      error: entry.error, state: newer ? 'update' : 'installed', removable: Boolean(entry.store), size: 0,
    }
  }),
])
/** What the store has that isn't here. */
const there = computed<Card[]>(() => offers.value
  .filter((one) => one.state === '' || one.state === 'taken')
  .map((one) => ({
    id: one.id, about: one.description, error: '', state: one.state, removable: false, size: one.size,
    theme: resolveAppTheme({ id: one.id, manifest: { name: one.name, author: one.author, colors: one.colors, app: one.app }, files: [], error: '' }),
  })))
const gone = computed(() => Boolean(mine.data.value) && !here.value.some((card) => card.id === picked.value && !card.error))

/** The theme something is being done to; one thing at a time. */
const busy = ref<string | null>(null)
async function work(id: string, job: () => Promise<void>): Promise<void> {
  if (busy.value !== null) return
  busy.value = id
  try {
    await job()
  } catch (error) {
    toasts.toast(said(error), 'bad')
  } finally {
    busy.value = null
  }
}

async function wear(entry: ThemeEntry | null): Promise<void> {
  await status.saveConfig({ ui: { app_theme: entry?.id ?? '' } })
  applyAppTheme(resolveAppTheme(entry))
}
const use = (card: Card): Promise<void> => work(card.id, async () => {
  const entry = entries.value.find((one) => one.id === card.id)
  if (card.id && !entry) throw new Error(`${card.theme.name} isn't on this machine any more. Get it from the store again.`)
  await wear(entry ?? null)
})
/** Get a theme and put it on, or its newer version without changing what's on. */
const get = (card: Card): Promise<void> => work(card.id, async () => {
  await api.themeInstall(card.id)
  await Promise.all([mine.refetch(), store.refetch()])
  const entry = entries.value.find((one) => one.id === card.id)
  if (entry && (card.state === '' || card.id === picked.value)) await wear(entry)
})
const remove = (card: Card): Promise<void> => work(card.id, async () => {
  // Off first: nothing can wear what isn't there.
  if (card.id === picked.value) await wear(null)
  if (card.id === status.config.value?.ui?.big_picture_theme) await status.saveConfig({ ui: { big_picture_theme: '' } })
  await api.themeRemove(card.id)
  await Promise.all([mine.refetch(), store.refetch()])
})
</script>

<template>
  <div class="card theme-card">
    <div class="card-head">
      <div class="grow">
        <h3>Theme</h3>
        <p class="sub">Colors and fonts for the app. Big Picture has its own choice in Settings, Kiosk.</p>
      </div>
      <button class="btn small ghost" type="button" :disabled="mine.isFetching.value" @click="mine.refetch()">Look again</button>
    </div>
    <ul class="app-themes" aria-label="Your themes">
      <li v-for="card in here" :key="card.id" class="app-theme" :class="{ on: card.id === picked && !card.error }" :data-theme-id="card.id">
        <ThemePicture :theme="card.theme" />
        <strong>{{ card.theme.name }}</strong>
        <p class="sub">{{ card.error || card.about || (card.theme.author && `By ${card.theme.author}`) }}</p>
        <div class="acts">
          <button class="btn small" type="button" data-act="use" :aria-pressed="card.id === picked && !card.error" :disabled="busy !== null || Boolean(card.error) || card.id === picked" @click="use(card)">
            {{ card.id === picked && !card.error ? 'In use' : 'Use' }}
          </button>
          <button v-if="card.state === 'update'" class="btn small" type="button" data-act="update" :disabled="busy !== null" @click="get(card)">
            {{ busy === card.id ? 'Working…' : 'Update' }}
          </button>
          <button v-if="card.removable" class="btn small ghost" type="button" data-act="remove" :disabled="busy !== null" :aria-label="`Remove ${card.theme.name}`" @click="remove(card)">Remove</button>
        </div>
      </li>
    </ul>
    <p v-if="gone" class="note">The theme {{ picked }} can't be used any more, so the app has its own look. Pick another, or put its folder back.</p>
    <p v-if="mine.isError.value" class="note">Your own themes didn't load. The built-in one still works. Look again, or restart RomMArcade.</p>
    <p v-else-if="folder" class="hint">To add your own, put its folder in <code>{{ folder }}</code>.</p>
  </div>

  <div class="card theme-card">
    <div class="card-head">
      <div class="grow">
        <h3>Theme store</h3>
        <p class="sub">Free themes for the app and Big Picture.</p>
      </div>
      <button v-if="store.isError.value" class="btn small" type="button" data-act="retry" :disabled="store.isFetching.value" @click="store.refetch()">Try again</button>
    </div>
    <p v-if="store.isError.value" class="note">{{ said(store.error.value) }}</p>
    <p v-else-if="store.isPending.value" class="sub">Asking the theme store…</p>
    <p v-else-if="!there.length" class="sub">You have every theme in the store.</p>
    <ul v-else class="app-themes" aria-label="Themes in the store">
      <li v-for="card in there" :key="card.id" class="app-theme" :data-theme-id="card.id">
        <ThemePicture :theme="card.theme" />
        <strong>{{ card.theme.name }}</strong>
        <p class="sub">{{ card.state === 'taken' ? `You already have a theme folder called ${card.id}. Rename it to get this one.` : card.about }}</p>
        <div class="acts">
          <button class="btn small" type="button" data-act="get" :disabled="busy !== null || card.state === 'taken'" @click="get(card)">
            <AppIcon name="download" :size="15" /> {{ busy === card.id ? 'Working…' : 'Get and use' }}
          </button>
          <span class="sub">{{ fmtBytes(card.size) }}</span>
        </div>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.theme-card { margin-bottom: 16px; }
.app-themes { list-style: none; margin: 14px 0 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(min(230px, 100%), 1fr)); gap: 12px; }
.app-theme { display: flex; flex-direction: column; gap: 6px; padding: 10px; border: 1px solid var(--line); border-radius: 12px; background: var(--panel-2); overflow-wrap: anywhere; }
.app-theme.on { border-color: var(--cyan); box-shadow: inset 0 0 0 1px var(--cyan); }
.app-theme .sub { margin: 0; }
.acts { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: auto; padding-top: 6px; }
code { overflow-wrap: anywhere; user-select: text; }
</style>
