<script setup lang="ts">
import { computed, onActivated, ref } from 'vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import InputText from 'primevue/inputtext'
import ToggleSwitch from 'primevue/toggleswitch'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { HighScoreStatus } from '@/api/types'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { useFormDraft } from '@/composables/useFormDraft'
import AppIcon from '../ui/AppIcon.vue'

const status = useStatusStore()
const toasts = useToasts()
const queryClient = useQueryClient()

const section = computed(() => status.config.value?.highscores || {})
const enabled = computed(() => section.value.enabled !== false)
// A refused save sends the person to unlock and back (#279): the draft is what
// makes that trip a remedy.  Clean fields re-seed on activation; dirty ones stay.
const draft = useFormDraft(() => ({
  decoder: section.value.decoder || '',
  definitions: section.value.definitions || '',
  java: section.value.java || '',
  hiscore_dat: section.value.hiscore_dat || '',
}))
const decoder = field('decoder')
const definitions = field('definitions')
const java = field('java')
const hiscoreDat = field('hiscore_dat')
onActivated(() => draft.onActivate())

function field(key: 'decoder' | 'definitions' | 'java' | 'hiscore_dat') {
  return computed({
    get: () => draft.values.value[key],
    set: (value: string) => { draft.values.value[key] = value },
  })
}
const saving = ref(false)

const statusQuery = useQuery({
  queryKey: keys.highscoreStatus,
  queryFn: () => api.highscoreStatus(),
  staleTime: 10_000,
})
const tool = computed<HighScoreStatus | undefined>(() => statusQuery.data.value)
const installed = computed(() => Boolean(tool.value?.decoder?.installed))

async function save(next: Record<string, unknown>): Promise<void> {
  saving.value = true
  try {
    await api.saveConfig({ highscores: { enabled: enabled.value, ...next } })
    await status.refreshConfig()
    await queryClient.invalidateQueries({ queryKey: keys.highscoreStatus })
    await queryClient.invalidateQueries({ queryKey: keys.romRoot })
    toasts.toast('High-score settings saved', 'good')
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    saving.value = false
  }
}

async function toggle(value: boolean): Promise<void> {
  await save({ enabled: value })
}

async function savePaths(): Promise<void> {
  await save({
    decoder: decoder.value.trim(),
    definitions: definitions.value.trim(),
    java: java.value.trim(),
    hiscore_dat: hiscoreDat.value.trim(),
  })
}

async function recheck(): Promise<void> {
  await queryClient.invalidateQueries({ queryKey: keys.highscoreStatus })
  await queryClient.refetchQueries({ queryKey: keys.highscoreStatus })
}
</script>

<template>
  <div class="settings-emulators">
    <div class="card">
      <div class="card-head">
        <div class="grow">
          <h3>High scores</h3>
          <p class="sub">
            Arcade games keep their high-score table inside the memory they save.
            RomMArcade reads it with <b>hi2txt</b>, the tool that knows how each
            machine lays its table out. Nothing is transcribed or guessed.
          </p>
        </div>
        <label class="plat-toggle">
          <ToggleSwitch :model-value="enabled" :disabled="saving" @update:model-value="(value) => toggle(Boolean(value))" />
          Show the tab
        </label>
      </div>

      <div v-if="tool" class="emu-status">
        <div class="glyph"><AppIcon name="trophy" :size="22" /></div>
        <div class="txt">
          <div class="t">
            {{ installed ? tool.decoder?.label || 'hi2txt' : 'hi2txt is not installed' }}
          </div>
          <div class="s">
            {{ installed
              ? `${tool.definitions_count.toLocaleString()} machine descriptions${tool.java ? ` · Java at ${tool.java}` : ' · no Java runtime on PATH'}`
              : `Point the decoder at hi2txt.jar, an openhi2txt binary, or the folder holding either. ${tool.known_games.toLocaleString()} machines are known.` }}
          </div>
        </div>
        <span class="badge" :class="installed ? 'local' : 'cloud'">{{ installed ? 'Ready' : 'Not found' }}</span>
      </div>

      <div class="field" style="margin-top:14px">
        <label for="hi2txtDecoder">Decoder</label>
        <InputText
          id="hi2txtDecoder"
          v-model="decoder"
          placeholder="~/.local/share/rommarcade/hi2txt/hi2txt.jar"
          spellcheck="false"
        />
        <div class="hint">
          The tool RomMArcade runs. A <span class="mono">hi2txt.jar</span> needs a Java
          runtime; an <span class="mono">openhi2txt</span> binary does not. Empty means
          "look in RomMArcade's data folder, then on PATH".
        </div>
      </div>

      <div class="field">
        <label for="hi2txtDefinitions">Definitions</label>
        <InputText
          id="hi2txtDefinitions"
          v-model="definitions"
          placeholder="the db folder next to the tool"
          spellcheck="false"
        />
        <div class="hint">
          The folder of <span class="mono">&lt;machine&gt;.xml</span> descriptions. Left
          empty, the <span class="mono">db</span> folder beside the tool is used. These
          files are GPL and are never bundled with RomMArcade.
        </div>
      </div>

      <div class="field">
        <label for="hi2txtJava">Java</label>
        <InputText id="hi2txtJava" v-model="java" placeholder="java on PATH" spellcheck="false" />
        <div class="hint">Only needed when <span class="mono">java</span> is not on PATH.</div>
      </div>

      <div class="field">
        <label for="hi2txtHiscoreDat">hiscore.dat</label>
        <InputText
          id="hi2txtHiscoreDat"
          v-model="hiscoreDat"
          placeholder="found beside the MAME folders"
          spellcheck="false"
        />
        <div class="hint">
          Optional. Some machines have more than one possible table layout; this file
          says which one the machine in use writes.
        </div>
      </div>

      <div class="row end" style="margin-top:14px; gap:8px">
        <button class="btn small" type="button" :disabled="statusQuery.isFetching.value" @click="recheck">
          <span v-if="statusQuery.isFetching.value" class="spinner" />
          <AppIcon v-else name="refresh" :size="14" />
          Check again
        </button>
        <button class="btn small primary" type="button" :disabled="saving" @click="savePaths">
          <span v-if="saving" class="spinner" />
          <AppIcon v-else name="check" :size="14" />
          Save
        </button>
      </div>
    </div>
  </div>
</template>