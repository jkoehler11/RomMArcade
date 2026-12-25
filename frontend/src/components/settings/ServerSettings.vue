<script setup lang="ts">
import { computed, onActivated, onBeforeUnmount, ref } from 'vue'
import { useQueryClient } from '@tanstack/vue-query'
import { useConfirm } from 'primevue/useconfirm'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'
import Select from 'primevue/select'
import { api, ApiError } from '@/api/client'
import type { PairStart, ServerAuth } from '@/api/types'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { useFormDraft } from '@/composables/useFormDraft'
import { hostOf } from '@/lib/format'
import { describeServer, type ServerNote } from '@/lib/serverError'
import AppIcon from '../ui/AppIcon.vue'
import { isAndroidShell } from '@/lib/tauri'
import AccountSettings from './AccountSettings.vue'
import RemoteInstalls from './RemoteInstalls.vue'
import RomMPermissions from './RomMPermissions.vue'

const status = useStatusStore()
const toasts = useToasts()
const confirm = useConfirm()
const queryClient = useQueryClient()

const config = computed(() => status.config.value)
const server = computed(() => status.server.value)
const servers = computed(() => config.value?.servers || [])
const active = computed(() => servers.value.find((entry) => entry.id === config.value?.active_server))
const auth = computed<ServerAuth>(() => active.value?.auth ?? { mode: 'none' })

// A refused save sends the person to unlock and come back; the draft is what
// makes that round trip a remedy rather than a punishment. Clean forms re-seed
// on activation, dirty ones survive.
const draft = useFormDraft(() => ({
  url: server.value.url || '',
  name: server.value.name || '',
}))
const url = computed({
  get: () => draft.values.value.url,
  set: (value: string) => { draft.values.value.url = value },
})
const name = computed({
  get: () => draft.values.value.name,
  set: (value: string) => { draft.values.value.name = value },
})
onActivated(() => draft.onActivate())
const mode = ref<'pair' | 'token' | 'password'>(
  auth.value.mode === 'token' ? 'token' : auth.value.mode === 'password' ? 'password' : 'pair',
)
const token = ref('')
const username = ref(auth.value.mode === 'password' ? auth.value.username || '' : '')
const password = ref('')
const testing = ref(false)
const testNote = ref<ServerNote | null>(null)
// The line describes the server on disk now; a Test result outranks it until
// `save()` clears the note before re-reading.
// An address that can't be used was never asked, so its own reason is the state.
const described = computed<ServerNote>(() => (active.value?.problem
  ? { text: `${active.value.problem} The library stays empty until you correct the address here or use another server.`, tone: 'bad' }
  : describeServer(server.value)))
const statusLine = computed(() => testNote.value?.text ?? described.value.text)
const statusTone = computed(() => testNote.value?.tone ?? described.value.tone)

const pairOpen = ref(false)
const pair = ref<PairStart | null>(null)
const pairState = ref('Waiting for approval…')
let pairTimer: ReturnType<typeof setTimeout> | undefined
let pairStarted = 0

const modeOptions = [
  { label: 'Pair a new token', value: 'pair' },
  { label: 'Client token', value: 'token' },
  { label: 'Username & password', value: 'password' },
]

/** Counts sign-ins, since a new token can leave the server and user as they were. */
const signIns = ref(0)
const signIn = computed(() => `${config.value?.active_server}:${server.value.user?.username ?? ''}:${signIns.value}`)

async function refresh(): Promise<void> {
  await status.load()
  signIns.value += 1
  await queryClient.invalidateQueries()
}

async function test(): Promise<void> {
  testing.value = true
  testNote.value = { text: 'Testing…', tone: '' }
  try {
    const { server } = await api.testServer({ url: url.value.trim() })
    testNote.value = {
      text: `Reachable · RomM ${server?.version || ''}${server?.user ? ` · ${server.user.username}` : ''}`,
      tone: 'good',
    }
  } catch (error) {
    testNote.value = { text: error instanceof Error ? error.message : String(error), tone: 'bad' }
  } finally {
    testing.value = false
  }
}

async function save(): Promise<void> {
  const cleanUrl = url.value.trim()
  if (!cleanUrl) {
    toasts.toast('Enter a server URL first.', 'bad')
    return
  }
  try {
    if (mode.value === 'pair') {
      await api.saveConfig({ server: { url: cleanUrl, name: name.value.trim() } })
      testNote.value = null
      await status.load()
      await startPairing()
      return
    }
    const body: Record<string, unknown> = { server: { url: cleanUrl, name: name.value.trim() } }
    if (mode.value === 'token' && token.value) body.server = { ...(body.server as object), auth: { mode: 'token', token: token.value } }
    else if (mode.value === 'password' && username.value && password.value) {
      body.server = { ...(body.server as object), auth: { mode: 'password', username: username.value, password: password.value } }
    }
    await api.saveConfig(body)
    token.value = ''
    password.value = ''
    // Cleared before the re-read so the line describes the server now on disk,
    // not the test result for the address that just got replaced.
    testNote.value = null
    await refresh()
    toasts.toast('Server saved', 'good')
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  }
}

async function activate(id: string): Promise<void> {
  try {
    const result = await api.activateServer(id)
    await refresh()
    // Saving writes to the active server, so the form has to show that one.
    draft.onActivate()
    const entry = result.server
    toasts.toast(`Now using ${entry?.name || hostOf(entry?.url)}`, 'good')
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  }
}

function remove(id: string): void {
  confirm.require({
    message: 'Remove this RomM address? The library it fed is only a cache; a local install stays on disk.',
    header: 'Remove server',
    icon: 'pi pi-exclamation-triangle',
    acceptLabel: 'Remove',
    rejectLabel: 'Cancel',
    acceptClass: 'p-button-danger',
    accept: async () => {
      try {
        await api.removeServer(id)
        await refresh()
        draft.onActivate()
        toasts.toast('Server removed', 'good')
      } catch (error) {
        toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
      }
    },
  })
}

/** The pairing under way signs another account in, beside this one. */
const another = ref(false)

async function startPairing(account = false): Promise<void> {
  try {
    const started = await api.pairStart(account
      ? { url: server.value.url, account: true }
      : { url: url.value.trim() })
    another.value = account
    pair.value = started
    pairState.value = 'Waiting for approval…'
    pairStarted = Date.now()
    pairOpen.value = true
    schedule()
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  }
}

function schedule(): void {
  clearTimeout(pairTimer)
  const wait = Math.max(3, Number(pair.value?.interval) || 5) * 1000
  pairTimer = setTimeout(poll, wait)
}

async function poll(): Promise<void> {
  if (!pairOpen.value || !pair.value?.device_code) return
  try {
    const result = await api.pairPoll({ device_code: pair.value.device_code, account: another.value })
    if (result.status === 'approved') {
      pairOpen.value = false
      await refresh()
      toasts.toast(`Paired as ${result.user?.username || 'a RomM user'}`, 'good')
      return
    }
    if (result.status === 'denied' || result.status === 'expired') {
      pairOpen.value = false
      toasts.toast(result.status === 'denied' ? 'Pairing was denied in RomM' : 'The pairing code expired', 'bad')
      return
    }
  } catch (error) {
    // Keep waiting; the code is valid until it expires.  A second account has
    // to wait for a running game, so that is said.
    if (another.value) pairState.value = error instanceof Error ? error.message : String(error)
  }
  if (Date.now() - pairStarted < (Number(pair.value?.expires_in) || 600) * 1000) schedule()
}

onBeforeUnmount(() => clearTimeout(pairTimer))
</script>

<template>
  <div class="server-settings">
    <div class="card">
      <div class="card-head">
        <div class="grow">
          <h3>Servers</h3>
          <p class="sub">RomMArcade can keep several RomM addresses and switch between them. The active one feeds the library.</p>
        </div>
      </div>
      <div v-if="servers.length" class="server-list">
        <div v-for="entry in servers" :key="entry.id" class="server-row">
          <div class="info">
            <div class="name">{{ entry.name || hostOf(entry.url) }}</div>
            <div class="url">{{ entry.url }}</div>
            <div v-if="entry.problem" class="hint bad" data-test="server-problem">{{ entry.problem }} {{ entry.id === config?.active_server ? 'Correct the address below, or remove it.' : 'Remove it, or use it and correct the address below.' }}</div>
          </div>
          <span v-if="entry.problem" class="pillty fix">Needs fixing</span>
          <span v-if="entry.id === config?.active_server" class="pillty">Active</span>
          <button v-else class="btn small ghost" type="button" :disabled="Boolean(testing)" @click="activate(entry.id)">Use</button>
          <button class="icon-btn small" type="button" title="Remove server" :aria-label="`Remove ${entry.url}`" @click="remove(entry.id)">
            <AppIcon name="trash" :size="14" />
          </button>
        </div>
      </div>
      <p v-else class="hint" style="margin-bottom:14px">No server yet. Add the address of your RomM server below.</p>

      <div class="divider" />

      <div class="form-grid">
        <div class="field span">
          <label for="srvUrl">Server URL</label>
          <InputText id="srvUrl" v-model="url" placeholder="http://192.168.86.30:7676" spellcheck="false" />
        </div>
        <div class="field">
          <label for="srvName">Display name</label>
          <InputText id="srvName" v-model="name" placeholder="Living-room RomM" />
        </div>
        <div class="field">
          <label for="srvAuthMode">Authentication</label>
          <Select id="srvAuthMode" v-model="mode" :options="modeOptions" option-label="label" option-value="value" />
        </div>

        <div v-if="mode === 'pair'" class="field span">
          <div class="hint">Save the address, then start a pairing to approve in RomM. This creates a token dedicated to RomMArcade.</div>
          <button class="btn" type="button" style="margin-top:10px" @click="startPairing()"><AppIcon name="server" /> Start pairing</button>
        </div>
        <div v-else-if="mode === 'token'" class="field span">
          <label for="srvToken">Client token</label>
          <InputText id="srvToken" v-model="token" type="password" :placeholder="auth.has_secret ? '•••••••• stored, leave blank to keep' : 'rmm_…'" autocomplete="off" />
          <div class="hint">A token from RomM, Client tokens. Leave the masked value untouched to keep the stored one.</div>
        </div>
        <template v-else>
          <div class="field">
            <label for="srvUser">Username</label>
            <InputText id="srvUser" v-model="username" placeholder="james" autocomplete="username" />
          </div>
          <div class="field">
            <label for="srvPass">Password</label>
            <InputText id="srvPass" v-model="password" type="password" :placeholder="auth.has_secret ? '•••••••• stored, leave blank to keep' : ''" autocomplete="current-password" />
          </div>
        </template>
      </div>

      <p class="hint server-status" :class="statusTone">{{ statusLine }}</p>

      <div class="row end" style="margin-top:16px">
        <button class="btn" type="button" :disabled="testing" @click="test">
          <span v-if="testing" class="spinner" />
          <AppIcon v-else name="refresh" />
          Test
        </button>
        <button class="btn primary" type="button" @click="save"><AppIcon name="check" /> Save server</button>
      </div>
    </div>

    <AccountSettings v-if="server.reachable && server.user && !isAndroidShell()" @pair="startPairing(true)" @changed="signIns += 1" />

    <RemoteInstalls v-if="server.reachable && server.user" :sign-in="signIn" @pair="startPairing()" />

    <RomMPermissions v-if="server.reachable && server.user" :sign-in="signIn" @pair="startPairing()" />

    <Dialog v-model:visible="pairOpen" modal header="Pair with RomM" :style="{ width: 'min(460px, calc(100vw - 28px))' }" :draggable="false">
      <div class="pair-sheet">
        <p v-if="another">Open this address where the other person is signed in to RomM, and approve the device there.</p>
        <p v-else>Open this address in RomM and approve the device. RomMArcade receives its own token.</p>
        <div class="pair-box">
          <div class="pair-code">{{ pair?.user_code }}</div>
          <a class="pair-url" :href="pair?.verification_url" target="_blank" rel="noreferrer">{{ pair?.verification_url }}</a>
          <div class="pair-wait"><span class="spinner" /> {{ pairState }}</div>
        </div>
        <div class="row end">
          <button class="btn ghost" type="button" @click="pairOpen = false">Later</button>
        </div>
      </div>
    </Dialog>
  </div>
</template>

<style scoped>
.server-settings { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; }
.server-settings > * { min-width: 0; }
.server-list { display: grid; gap: 6px; margin-bottom: 6px; }
.server-row { display: flex; align-items: center; gap: 10px; padding: 10px 12px; border: 1px solid var(--line-soft); border-radius: 10px; background: color-mix(in srgb, var(--bg) 35%, transparent); }
.server-row .info { flex: 1; min-width: 0; }
.server-row .fix { color: var(--red); border-color: currentColor; }
.server-row .name { font-weight: 650; }
.server-row .url { font-family: var(--mono); font-size: 12px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; }
.pair-sheet { display: grid; gap: 12px; }
.pair-box { display: grid; gap: 8px; justify-items: center; padding: 18px; border: 1px solid var(--line); border-radius: 12px; background: color-mix(in srgb, var(--bg) 40%, transparent); }
.pair-code { font-family: var(--mono); font-size: 30px; letter-spacing: .18em; color: var(--cyan); }
.pair-url { font-size: 12.5px; color: var(--muted); word-break: break-all; }
.pair-wait { display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--muted); }
</style>