<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import { api } from '@/api/client'
import type { PairStart } from '@/api/types'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import AppIcon from '@/components/ui/AppIcon.vue'

const router = useRouter()
const status = useStatusStore()
const toasts = useToasts()

const step = ref(1)
const url = ref(status.server.value.url || '')
const name = ref(status.server.value.name || '')
const mode = ref<'pair' | 'token' | 'password'>('pair')
const token = ref('')
const username = ref('')
const password = ref('')
const testing = ref(false)
const testLine = ref('')
const testTone = ref('')
const busy = ref(false)

const pair = ref<PairStart | null>(null)
const pairState = ref('')
let pairTimer: ReturnType<typeof setTimeout> | undefined
let pairStarted = 0

const layout = ref<Awaited<ReturnType<typeof api.emulationLayout>> | null>(null)
const preset = ref('')
const root = ref('')

const modeOptions = [
  { label: 'Pair a new token', value: 'pair' },
  { label: 'Client token', value: 'token' },
  { label: 'Username & password', value: 'password' },
]

const canContinue = computed(() => {
  if (step.value === 1) return Boolean(url.value.trim())
  if (step.value === 2) {
    if (mode.value === 'pair') return Boolean(pair.value)
    if (mode.value === 'token') return Boolean(token.value)
    return Boolean(username.value && password.value)
  }
  return true
})

const chosenPreset = computed(() => (layout.value?.presets || []).find((entry) => entry.id === preset.value))

async function test(): Promise<void> {
  testing.value = true
  testLine.value = 'Testing…'
  testTone.value = ''
  try {
    const result = await api.testServer({ url: url.value.trim() })
    testLine.value = `Reachable · RomM ${result.version || ''}${result.user ? ` · ${result.user.username}` : ''}`
    testTone.value = 'good'
  } catch (error) {
    testLine.value = error instanceof Error ? error.message : String(error)
    testTone.value = 'bad'
  } finally {
    testing.value = false
  }
}

async function saveServer(): Promise<void> {
  busy.value = true
  try {
    const body: Record<string, unknown> = { server: { url: url.value.trim(), name: name.value.trim() } }
    if (mode.value === 'token' && token.value) body.server = { ...(body.server as object), auth: { mode: 'token', token: token.value } }
    if (mode.value === 'password' && username.value && password.value) {
      body.server = { ...(body.server as object), auth: { mode: 'password', username: username.value, password: password.value } }
    }
    await api.saveConfig(body)
    await status.load()
    step.value = 2
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    busy.value = false
  }
}

async function startPairing(): Promise<void> {
  busy.value = true
  try {
    await api.saveConfig({ server: { url: url.value.trim(), name: name.value.trim() } })
    pair.value = await api.pairStart({ url: url.value.trim(), name: name.value.trim() })
    pairState.value = 'Waiting for approval…'
    pairStarted = Date.now()
    schedule()
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    busy.value = false
  }
}

function schedule(): void {
  clearTimeout(pairTimer)
  pairTimer = setTimeout(poll, Math.max(3, Number(pair.value?.interval) || 5) * 1000)
}

async function poll(): Promise<void> {
  if (!pair.value?.device_code) return
  try {
    const result = await api.pairPoll({ device_code: pair.value.device_code })
    if (result.status === 'approved') {
      pairState.value = `Paired as ${result.user?.username || 'a RomM user'}`
      await status.load()
      await loadLayout()
      step.value = 3
      return
    }
    if (result.status === 'denied' || result.status === 'expired') {
      pairState.value = result.status === 'denied' ? 'Pairing was denied in RomM' : 'The pairing code expired'
      return
    }
  } catch {
    /* keep waiting */
  }
  if (Date.now() - pairStarted < (Number(pair.value.expires_in) || 600) * 1000) schedule()
}

async function loadLayout(): Promise<void> {
  try {
    layout.value = await api.emulationLayout()
    preset.value = layout.value.requested_preset || layout.value.preset || ''
    root.value = layout.value.root || ''
  } catch {
    layout.value = null
  }
}

async function next(): Promise<void> {
  if (step.value === 1) {
    await saveServer()
    await loadLayout()
    return
  }
  if (step.value === 2) {
    if (mode.value === 'pair') {
      await startPairing()
      return
    }
    step.value = 3
    await loadLayout()
    return
  }
  await finish()
}

async function finish(): Promise<void> {
  busy.value = true
  try {
    if (layout.value && preset.value) {
      await api.setEmulationLayout({ preset: preset.value, root: root.value.trim(), create: true })
    }
    await status.load()
    toasts.toast('RomMArcade is ready', 'good')
    await router.replace('/')
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    busy.value = false
  }
}

onMounted(async () => {
  if (status.status.value?.configured) {
    url.value = status.server.value.url || url.value
    name.value = status.server.value.name || name.value
    step.value = 3
    await loadLayout()
  }
})

onBeforeUnmount(() => clearTimeout(pairTimer))
</script>

<template>
  <div class="setup-wizard">
    <header class="setup-head">
      <div class="boot-mark"><span>RomM</span><span>Arcade</span></div>
      <h1 class="page-title">Let's connect your library</h1>
      <p class="page-sub">Three steps: the RomM address, how RomMArcade signs in, and where games live on this machine.</p>
      <ol class="setup-steps">
        <li :class="{ active: step === 1, done: step > 1 }">Server</li>
        <li :class="{ active: step === 2, done: step > 2 }">Sign in</li>
        <li :class="{ active: step === 3 }">Game folders</li>
      </ol>
    </header>

    <div v-if="step === 1" class="card setup-card">
      <h2>1 · The RomM server</h2>
      <p class="sub">The address you open RomM at in a browser. A hostname defaults to HTTPS; a LAN address can be http.</p>
      <div class="form-grid">
        <div class="field span">
          <label for="setupUrl">Server URL</label>
          <InputText id="setupUrl" v-model="url" placeholder="http://192.168.86.30:7676" spellcheck="false" />
        </div>
        <div class="field span">
          <label for="setupName">Display name (optional)</label>
          <InputText id="setupName" v-model="name" placeholder="Living-room RomM" />
        </div>
      </div>
      <p v-if="testLine" class="hint" :class="testTone">{{ testLine }}</p>
      <div class="row end" style="margin-top:16px">
        <button class="btn" type="button" :disabled="testing || !url.trim()" @click="test">
          <span v-if="testing" class="spinner" /><AppIcon v-else name="refresh" /> Test
        </button>
        <button class="btn primary" type="button" :disabled="!canContinue || busy" @click="next">
          Continue <AppIcon name="arrow" />
        </button>
      </div>
    </div>

    <div v-else-if="step === 2" class="card setup-card">
      <h2>2 · How RomMArcade signs in</h2>
      <p class="sub">A paired token is dedicated to this machine and can be revoked in RomM without touching your account password.</p>
      <div class="field">
        <label for="setupMode">Authentication</label>
        <Select id="setupMode" v-model="mode" :options="modeOptions" option-label="label" option-value="value" />
      </div>

      <div v-if="mode === 'pair'" class="pair-box" style="margin-top:14px">
        <template v-if="pair">
          <div class="pair-code">{{ pair.user_code }}</div>
          <a class="pair-url" :href="pair.verification_url" target="_blank" rel="noreferrer">{{ pair.verification_url }}</a>
          <div class="pair-wait"><span class="spinner" /> {{ pairState }}</div>
        </template>
        <template v-else>
          <p class="hint">Save the address, then start a pairing to approve in RomM. This creates a token dedicated to RomMArcade.</p>
        </template>
      </div>

      <div v-else-if="mode === 'token'" class="field" style="margin-top:14px">
        <label for="setupToken">Client token</label>
        <InputText id="setupToken" v-model="token" type="password" placeholder="rmm_…" autocomplete="off" />
        <p class="hint">Find it in RomM under Client tokens. It needs the scopes for the things you want to do.</p>
      </div>

      <div v-else class="form-grid" style="margin-top:14px">
        <div class="field">
          <label for="setupUser">Username</label>
          <InputText id="setupUser" v-model="username" autocomplete="username" />
        </div>
        <div class="field">
          <label for="setupPass">Password</label>
          <InputText id="setupPass" v-model="password" type="password" autocomplete="current-password" />
        </div>
      </div>

      <div class="row end" style="margin-top:18px">
        <button class="btn ghost" type="button" @click="step = 1">Back</button>
        <button class="btn primary" type="button" :disabled="!canContinue || busy" @click="next">
          <span v-if="busy" class="spinner" /><AppIcon v-else name="check" />
          {{ mode === 'pair' ? 'Start pairing' : 'Continue' }}
        </button>
      </div>
    </div>

    <div v-else class="card setup-card">
      <h2>3 · Where games live</h2>
      <p class="sub">EmuLibrary keeps ROMs, BIOS, saves, states and tools in one root. Its defaults follow your OS; change them here if you keep a library elsewhere.</p>

      <template v-if="layout">
        <div class="form-grid">
          <div class="field">
            <label for="setupPreset">Directory structure</label>
            <Select id="setupPreset" v-model="preset" :options="layout.presets || []" option-label="label" option-value="id" />
          </div>
          <div class="field">
            <label for="setupRoot">Root</label>
            <InputText id="setupRoot" v-model="root" spellcheck="false" />
          </div>
        </div>
        <p class="hint">{{ chosenPreset?.description || '' }}</p>
        <div class="facts" style="margin-top:12px">
          <div class="fact wide"><div class="k">ROMs</div><div class="v mono" :title="layout.roms_root">{{ layout.roms_root }}</div></div>
          <div class="fact wide"><div class="k">BIOS</div><div class="v mono" :title="layout.bios_root">{{ layout.bios_root }}</div></div>
          <div class="fact wide"><div class="k">Saves</div><div class="v mono" :title="layout.saves_root">{{ layout.saves_root }}</div></div>
          <div class="fact wide"><div class="k">States</div><div class="v mono" :title="layout.states_root">{{ layout.states_root }}</div></div>
        </div>
      </template>
      <p v-else class="note">EmuLibrary is not available, so game folders cannot be chosen here. The library still browses; installs stay off until a provider is installed.</p>

      <div class="row end" style="margin-top:18px">
        <button class="btn ghost" type="button" @click="step = 2">Back</button>
        <button class="btn primary" type="button" :disabled="busy" @click="finish">
          <span v-if="busy" class="spinner" /><AppIcon v-else name="play" /> Enter the arcade
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.setup-wizard { max-width: 760px; margin: 0 auto; display: grid; gap: 22px; }
.setup-head { text-align: center; display: grid; gap: 10px; justify-items: center; padding-top: 24px; }
.setup-head .boot-mark { font-size: 30px; }
.setup-steps { display: flex; gap: 8px; list-style: none; padding: 0; margin: 6px 0 0; }
.setup-steps li { font-family: var(--mono); font-size: 11px; letter-spacing: .08em; text-transform: uppercase; color: var(--muted-2); border: 1px solid var(--line); border-radius: 8px; padding: 5px 12px; }
.setup-steps li.active { color: var(--cyan); border-color: rgba(57,230,255,.4); }
.setup-steps li.done { color: var(--green); border-color: rgba(85,242,164,.3); }
.setup-card { padding: 24px; }
.setup-card h2 { margin: 0 0 4px; font-size: 20px; }
.pair-box { display: grid; gap: 8px; justify-items: center; padding: 18px; border: 1px solid var(--line); border-radius: 12px; background: rgba(10,13,24,.4); }
.pair-code { font-family: var(--mono); font-size: 30px; letter-spacing: .18em; color: var(--cyan); }
.pair-url { font-size: 12.5px; color: var(--muted); word-break: break-all; }
.pair-wait { display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--muted); }
</style>
