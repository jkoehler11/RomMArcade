<script setup lang="ts">
/**
 * The setup's last step (#268): the theme, and how much the app moves and
 * blurs.  Nothing is fetched or saved until the step is confirmed, and the
 * theme store not answering doesn't hold the setup up.
 */
import { computed, onMounted, ref } from 'vue'
import { api } from '@/api/client'
import type { StoreTheme, ThemeEntry } from '@/api/types'
import { useStatusStore } from '@/composables/useStatus'
import { resolveAppTheme, type AppTheme } from '@/lib/appTheme'
import { said } from '@/lib/said'
import AppIcon from '@/components/ui/AppIcon.vue'
import ThemePicture from '@/components/settings/ThemePicture.vue'

const props = defineProps<{
  /** Opens in Big Picture, which then gets the same theme. */
  arcade?: boolean
  /** The setup is finishing. */
  busy?: boolean
}>()
const emit = defineEmits<{ back: []; done: [] }>()

const status = useStatusStore()
const ui = status.config?.value?.ui ?? {}

const EFFECTS = [
  { id: '', name: 'Automatic', about: 'RomMArcade picks by how fast this machine is.' },
  { id: 'high', name: 'Full', about: 'Blur and movement everywhere.' },
  { id: 'low', name: 'Reduced', about: 'For a Raspberry Pi or an older computer.' },
]

interface Card { id: string; theme: AppTheme; fetch: boolean }
const mine = ref<ThemeEntry[]>([])
const offers = ref<StoreTheme[]>([])
const asking = ref(true)
const storeProblem = ref('')
const theme = ref(ui.app_theme || '')
const effects = ref(EFFECTS.some((one) => one.id === ui.perf) ? ui.perf : '')
const saving = ref(false)
const problem = ref('')

const cards = computed<Card[]>(() => [
  { id: '', theme: resolveAppTheme(), fetch: false },
  ...mine.value.filter((entry) => !entry.error).map((entry) => ({ id: entry.id, theme: resolveAppTheme(entry), fetch: false })),
  ...offers.value.filter((one) => one.state === '').map((one) => ({
    id: one.id, fetch: true,
    theme: resolveAppTheme({ id: one.id, manifest: { name: one.name, author: one.author, colors: one.colors, app: one.app }, files: [], error: '' }),
  })),
])

onMounted(async () => {
  const [own, store] = await Promise.allSettled([api.themes(), api.themeStore()])
  if (own.status === 'fulfilled') mine.value = own.value.themes
  if (store.status === 'fulfilled') offers.value = store.value.themes
  else storeProblem.value = said(store.reason)
  asking.value = false
})

async function confirm(): Promise<void> {
  if (saving.value) return
  saving.value = true
  problem.value = ''
  try {
    const card = cards.value.find((one) => one.id === theme.value)
    if (card?.fetch) {
      await api.themeInstall(card.id)
      // It is here now, also when what comes next fails.
      offers.value = offers.value.map((one) => (one.id === card.id ? { ...one, state: 'installed' as const } : one))
      mine.value = (await api.themes()).themes
    }
    const patch: Record<string, string> = {}
    if (theme.value !== (ui.app_theme || '')) {
      patch.app_theme = theme.value
      if (props.arcade) patch.big_picture_theme = theme.value
    }
    if (effects.value !== (ui.perf || '')) patch.perf = effects.value || ''
    if (Object.keys(patch).length) await api.saveConfig({ ui: patch })
    emit('done')
  } catch (error) {
    problem.value = `${said(error)} The look isn't saved. Try again, or pick another theme; you can change it later in Settings, Appearance.`
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div class="card setup-card" data-test="look-step">
    <h2>5 · How it looks</h2>
    <p class="sub">{{ props.arcade ? 'The theme is for the app and Big Picture.' : 'The theme is for the app. Big Picture has its own in Settings, Kiosk.' }} You can change it later.</p>

    <div class="looks" role="radiogroup" aria-label="Theme">
      <button
        v-for="card in cards"
        :key="card.id"
        type="button"
        class="look"
        role="radio"
        :aria-checked="card.id === theme"
        :data-theme-id="card.id"
        :disabled="saving || props.busy"
        @click="theme = card.id"
      >
        <ThemePicture :theme="card.theme" />
        <strong>{{ card.theme.name }}</strong>
      </button>
    </div>
    <p v-if="asking" class="hint" role="status"><span class="spinner" /> Asking the theme store for more…</p>
    <p v-else-if="storeProblem" class="hint" data-test="store-problem">{{ storeProblem }} So only the themes on this machine are here. The store is also in Settings, Appearance.</p>

    <h3>Effects</h3>
    <div class="effects" role="radiogroup" aria-label="Effects">
      <button
        v-for="one in EFFECTS"
        :key="one.id"
        type="button"
        class="look"
        role="radio"
        :aria-checked="one.id === effects"
        :data-effects="one.id"
        :disabled="saving || props.busy"
        @click="effects = one.id"
      >
        <strong>{{ one.name }}</strong>
        <span class="sub">{{ one.about }}</span>
      </button>
    </div>

    <p v-if="problem" class="hint bad" role="alert" data-test="look-problem">{{ problem }}</p>
    <div class="row end" style="margin-top:18px">
      <button class="btn ghost" type="button" :disabled="saving || props.busy" @click="emit('back')">Back</button>
      <button class="btn primary" type="button" data-test="look-done" :disabled="saving || props.busy" @click="confirm">
        <span v-if="saving || props.busy" class="spinner" /><AppIcon v-else name="play" /> Enter the arcade
      </button>
    </div>
  </div>
</template>

<style scoped>
.setup-card { padding: 24px; }
.setup-card h2 { margin: 0 0 4px; font-size: 20px; }
.setup-card h3 { margin: 18px 0 8px; font-size: 15px; }
.setup-card > .hint { margin-top: 10px; }
.looks { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 10px; margin-top: 14px; }
.effects { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; }
.look {
  display: grid; gap: 6px; align-content: start; padding: 8px; text-align: left; font: inherit; color: var(--text); cursor: pointer;
  border: 1px solid var(--line); border-radius: 10px; background: var(--panel-2);
}
.look strong { font-size: 13px; }
.look .sub { font-size: 12px; margin: 0; }
.effects .look { padding: 10px 12px; }
.look:hover:not(:disabled) { border-color: var(--line-strong); }
.look:focus-visible { outline: 2px solid var(--cyan); outline-offset: 2px; }
.look[aria-checked="true"] { border-color: var(--cyan); box-shadow: inset 0 0 0 1px var(--cyan); }
.look:disabled { cursor: default; opacity: .7; }
</style>
