<script setup lang="ts">
/** Which theme Big Picture wears: the built-in one, or a folder of the person's. */
import { computed, ref } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { api } from '@/api/client'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { isColor, resolveTheme } from '@/kiosk/theme'

const status = useStatusStore()
const toasts = useToasts()
const busy = ref(false)

const themesQuery = useQuery({ queryKey: ['themes'], queryFn: () => api.themes(), staleTime: 0 })
const folder = computed(() => themesQuery.data.value?.folder || '')
const picked = computed(() => String(status.config.value?.ui?.big_picture_theme || ''))
const choices = computed(() => [
  { ...resolveTheme(), error: '' },
  ...(themesQuery.data.value?.themes || []).map((entry) => ({ ...resolveTheme(entry), id: entry.id, name: entry.error ? entry.id : resolveTheme(entry).name, error: entry.error })),
])
/** A picked theme whose folder was taken away: Big Picture is back on its own look. */
const gone = computed(() => Boolean(themesQuery.data.value) && !choices.value.some((theme) => theme.id === picked.value))
const swatches = (colors: Record<string, string>): string[] => [colors.background, colors.panel, colors.text, colors.accent]
  .filter((color): color is string => Boolean(color) && isColor(String(color)))

async function pick(id: string, name: string): Promise<void> {
  if (id === picked.value) return
  busy.value = true
  try {
    await status.saveConfig({ ui: { big_picture_theme: id } })
    toasts.toast(`Big Picture uses ${name} the next time it opens.`, 'good')
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="card bp-theme-card">
    <div class="card-head">
      <div class="grow">
        <h3>Big Picture theme</h3>
        <p class="sub">Colors, fonts, pictures and layout for Big Picture.</p>
      </div>
      <button class="btn small ghost" type="button" :disabled="themesQuery.isFetching.value" @click="themesQuery.refetch()">Look again</button>
    </div>
    <div class="theme-list" role="radiogroup" aria-label="Big Picture theme">
      <button
        v-for="theme in choices"
        :key="theme.id"
        class="theme-choice"
        type="button"
        role="radio"
        :aria-checked="theme.id === picked"
        :data-theme-id="theme.id"
        :disabled="busy || Boolean(theme.error)"
        @click="pick(theme.id, theme.name)"
      >
        <span class="swatches" aria-hidden="true"><i v-for="(color, at) in swatches(theme.colors)" :key="at" :style="{ background: color }" /></span>
        <span class="grow">
          <strong>{{ theme.name }}</strong>
          <span class="sub">{{ theme.error || (theme.id ? (theme.author ? `By ${theme.author}` : theme.id) : 'Comes with RomMArcade') }}</span>
        </span>
      </button>
    </div>
    <p v-if="gone" class="note">The theme {{ picked }} isn't in the folder any more, so Big Picture has its own look. Put it back, or pick another.</p>
    <p v-if="themesQuery.isError.value" class="note">Your own themes didn't load. The built-in one still works. Look again, or restart RomMArcade.</p>
    <p v-else-if="folder" class="hint">To get more, use the theme store in Settings, Appearance, or hold A or Enter on a platform in Big Picture and choose Themes. To add your own, put its folder in <code>{{ folder }}</code>.</p>
  </div>
</template>

<style scoped>
.bp-theme-card { margin-bottom: 16px; }
.theme-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 10px; margin-top: 12px; }
.theme-choice {
  display: flex; align-items: center; gap: 12px; padding: 12px 14px; text-align: left; cursor: pointer;
  border: 1px solid var(--line); border-radius: 10px; background: var(--panel-2); color: var(--text);
}
.theme-choice:hover:not(:disabled) { border-color: var(--line-strong); }
.theme-choice[aria-checked="true"] { border-color: var(--cyan); box-shadow: inset 0 0 0 1px var(--cyan); }
.theme-choice:disabled { cursor: default; opacity: .7; }
.theme-choice strong, .theme-choice .sub { display: block; overflow-wrap: anywhere; }
.swatches { flex: none; display: grid; grid-template-columns: 18px 18px; border-radius: 6px; overflow: hidden; border: 1px solid var(--line); }
.swatches i { height: 18px; }
code { overflow-wrap: anywhere; user-select: text; }
</style>
