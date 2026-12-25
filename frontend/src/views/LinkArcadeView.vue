<script setup lang="ts">
/**
 * Link a machine, arcade or desktop, from its QR code (#626).
 *
 * The code arrives from the system camera as a `rommarcade://link?…` link
 * (`?url=`) or from the in-app scanner.  The phone sends its RomM address to
 * the arcade, reads the waiting device from RomM, and asks "Set up this
 * arcade?".  RomM refuses that approval from a device-bound token (a phone
 * signed in by pairing), so the screen then asks for the RomM password once;
 * it is kept in this page only, for the approve or cancel call.
 *
 * A machine that is set up already shows a code that only links this phone:
 * the screen asks once, and RomM has no part in it.
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import InputText from 'primevue/inputtext'
import { api, ApiError } from '@/api/client'
import type { ArcadePending, ArcadeSent, LinkedArcade } from '@/api/types'
import { useArcades } from '@/composables/useArcades'
import { useStatusStore } from '@/composables/useStatus'
import { isAndroidShell } from '@/lib/tauri'
import { scrollPageTo } from '@/lib/pageScroll'
import { keepPendingLink, linkedAlready, rememberLinked } from '@/lib/pendingLink'
import AppIcon from '@/components/ui/AppIcon.vue'

type Stage = 'start' | 'scanning' | 'sending' | 'password' | 'confirm' | 'saving' | 'done' | 'cancelled' | 'error' | 'signin'

const route = useRoute()
const router = useRouter()
const status = useStatusStore()
const arcades = useArcades()

const stage = ref<Stage>('start')
const message = ref('')
const sent = ref<ArcadeSent | null>(null)
const pending = ref<ArcadePending | null>(null)
const name = ref('')
const username = ref('')
const password = ref('')
const passwordNote = ref('')
const acceptFewer = ref(false)
const doneName = ref('')
const doneId = ref('')
/** The code being linked: approving reads it again. */
const code = ref('')
/** The machine's RomM server, offered to a phone that has none. */
const offered = ref('')
const canScan = isAndroidShell()

const arcadeName = computed(() => sent.value?.target.name || 'the machine')
const fewer = computed(() => (pending.value?.missing.length || 0) > 0)
const canApprove = computed(() => Boolean(pending.value?.allowed.length) && (!fewer.value || acceptFewer.value) && stage.value === 'confirm')

function credentials(): Record<string, string> {
  return username.value && password.value ? { username: username.value, password: password.value } : {}
}

function codeOf(error: unknown): string {
  return error instanceof ApiError && typeof error.payload.code === 'string' ? error.payload.code : ''
}

function fail(error: unknown): void {
  message.value = error instanceof Error ? error.message : String(error)
  if (codeOf(error) === 'not_signed_in') {
    offered.value = error instanceof ApiError ? String(error.payload.server || '') : ''
    stage.value = 'signin'
    return
  }
  stage.value = 'error'
}

async function scanCode(): Promise<void> {
  stage.value = 'scanning'
  try {
    const scanner = await import('@tauri-apps/plugin-barcode-scanner')
    let permission = await scanner.checkPermissions()
    if (permission !== 'granted') permission = await scanner.requestPermissions()
    if (permission !== 'granted') {
      message.value = 'RomMArcade needs the camera to scan the machine\u2019s code. Allow it in Android\u2019s settings, or scan the code with the camera app.'
      stage.value = 'error'
      return
    }
    const result = await scanner.scan({ windowed: false, formats: [scanner.Format.QRCode] })
    await start(result.content)
  } catch (error) {
    // Backing out of the camera is not an error worth a red line.
    if (/cancel/i.test(String(error))) {
      stage.value = 'start'
      return
    }
    fail(error)
  }
}

/** The camera covers the page, so Back has to close it too. */
async function closeCamera(): Promise<void> {
  if (stage.value !== 'scanning') return
  stage.value = 'start'
  try {
    const scanner = await import('@tauri-apps/plugin-barcode-scanner')
    await scanner.cancel()
  } catch {
    /* it was not open yet */
  }
}

async function start(url: string): Promise<void> {
  code.value = url
  stage.value = 'sending'
  sent.value = null
  pending.value = null
  try {
    sent.value = await api.arcadeSend({ url })
    name.value = sent.value.target.name
    if (sent.value.manage_only) stage.value = 'confirm'
    else await readPending()
  } catch (error) {
    fail(error)
  }
}

async function readPending(): Promise<void> {
  if (!sent.value) return
  try {
    pending.value = await api.arcadePending({ user_code: sent.value.user_code, id: sent.value.target.id, ...credentials() })
    acceptFewer.value = false
    stage.value = 'confirm'
  } catch (error) {
    const code = codeOf(error)
    if (code === 'needs_password' || code === 'bad_password') {
      passwordNote.value = error instanceof Error ? error.message : ''
      if (code === 'bad_password') password.value = ''
      stage.value = 'password'
      return
    }
    fail(error)
  }
}

async function submitPassword(): Promise<void> {
  stage.value = 'sending'
  await readPending()
}

async function linkOnly(): Promise<void> {
  if (!sent.value) return
  stage.value = 'saving'
  try {
    const { arcade } = await api.arcadeLink({ url: code.value, name: name.value.trim() })
    await finish(arcade)
  } catch (error) {
    fail(error)
  }
}

async function finish(arcade: LinkedArcade): Promise<void> {
  rememberLinked(code.value)
  doneName.value = arcade.name
  doneId.value = arcade.id
  password.value = ''
  await arcades.load()
  stage.value = 'done'
}

async function manage(): Promise<void> {
  try {
    await arcades.select(doneId.value)
  } catch {
    /* its page opens anyway */
  }
  await router.push(`/arcade/${encodeURIComponent(doneId.value)}`)
}

/** Sign in, then come back to this code. */
async function signIn(): Promise<void> {
  keepPendingLink(code.value)
  await router.push({ path: '/setup', query: offered.value ? { server: offered.value } : {} })
}

async function approve(): Promise<void> {
  if (!sent.value || !pending.value) return
  stage.value = 'saving'
  try {
    const { arcade } = await api.arcadeApprove({
      url: code.value,
      user_code: sent.value.user_code,
      scopes: pending.value.allowed.map((entry) => entry.scope),
      name: name.value.trim() || sent.value.target.name,
      target: sent.value.target,
      ...credentials(),
    })
    await finish(arcade)
  } catch (error) {
    stage.value = 'confirm'
    fail(error)
  }
}

async function cancel(): Promise<void> {
  if (!sent.value || sent.value.manage_only) {
    await router.push('/')
    return
  }
  stage.value = 'saving'
  try {
    await api.arcadeDeny({ user_code: sent.value.user_code, ...credentials() })
  } catch {
    /* the machine's code runs out by itself */
  }
  password.value = ''
  stage.value = 'cancelled'
}

function scanAgain(): void {
  sent.value = null
  pending.value = null
  message.value = ''
  if (canScan) void scanCode()
  else stage.value = 'start'
}

function takeQuery(): void {
  const url = typeof route.query.url === 'string' ? route.query.url : ''
  if (!url) return
  // Android hands over the link that first opened the app every time it opens
  // it again; a code that has done its work is not a question any more.
  if (linkedAlready(url)) void router.replace('/')
  else void start(url)
}

watch(() => route.query.url, () => {
  void closeCamera()
  takeQuery()
})
onBeforeUnmount(closeCamera)
// Each step opens at its top: the confirm card is taller than a phone screen.
watch(stage, () => scrollPageTo(0))
onMounted(() => {
  username.value = status.server.value?.user?.username || ''
  takeQuery()
})
</script>

<template>
  <div class="link-page">
    <div class="card link-card">
      <template v-if="stage === 'start'">
        <h1 class="page-title">Scan a machine</h1>
        <p class="sub">On an arcade or a desktop, start RomMArcade's setup, or open <b>Settings</b>, then <b>Phone</b>. Scan the code it shows. Your phone and the machine need to be on the same network.</p>
        <button v-if="canScan" class="btn primary" type="button" data-test="scan" @click="scanCode"><AppIcon name="search" /> Scan the code</button>
        <p v-else class="hint">Scanning needs the RomMArcade app on your phone.</p>
      </template>

      <div v-else-if="stage === 'scanning' || stage === 'sending'" class="link-wait">
        <span class="spinner" /> {{ stage === 'scanning' ? 'Point the camera at the machine\u2019s code…' : `Talking to ${arcadeName}…` }}
      </div>

      <form v-else-if="stage === 'password'" class="link-form" @submit.prevent="submitPassword">
        <h1 class="page-title">Approve with your RomM password</h1>
        <p class="sub">{{ passwordNote || 'RomM asks for your password to approve a new device.' }}</p>
        <div class="field">
          <label for="linkUser">Username</label>
          <InputText id="linkUser" v-model="username" autocomplete="username" />
        </div>
        <div class="field">
          <label for="linkPass">Password</label>
          <InputText id="linkPass" v-model="password" type="password" autocomplete="current-password" />
        </div>
        <div class="row center">
          <button class="btn ghost" type="button" @click="cancel">Cancel</button>
          <button class="btn primary" type="submit" :disabled="!username || !password">Continue</button>
        </div>
      </form>

      <template v-else-if="(stage === 'confirm' || stage === 'saving') && sent?.manage_only">
        <h1 class="page-title">Manage this machine?</h1>
        <div class="facts">
          <div class="fact wide"><div class="k">Machine</div><div class="v">{{ sent.target.name }}</div></div>
          <div class="fact wide"><div class="k">RomM server</div><div class="v mono">{{ sent.server }}</div></div>
        </div>
        <div class="field link-name">
          <label for="manageName">Name this machine</label>
          <InputText id="manageName" v-model="name" :placeholder="sent.target.name" />
        </div>
        <p class="sub">This phone can then install and uninstall games on it while it is online.</p>
        <div class="row center">
          <button class="btn ghost" type="button" :disabled="stage === 'saving'" @click="cancel">Cancel</button>
          <button class="btn primary" type="button" data-test="link-only" :disabled="stage === 'saving'" @click="linkOnly">
            <span v-if="stage === 'saving'" class="spinner" /><AppIcon v-else name="check" /> Link
          </button>
        </div>
      </template>

      <template v-else-if="(stage === 'confirm' || stage === 'saving') && pending && sent">
        <h1 class="page-title">Set up this machine?</h1>
        <div class="facts">
          <div class="fact wide"><div class="k">Machine</div><div class="v">{{ sent.target.name }}</div></div>
          <div class="fact wide"><div class="k">RomM server</div><div class="v mono">{{ pending.server }}</div></div>
          <div class="fact wide"><div class="k">Signed in as</div><div class="v">{{ pending.user || username || 'you' }}</div></div>
        </div>
        <div class="field link-name">
          <label for="linkName">Name this machine</label>
          <InputText id="linkName" v-model="name" :placeholder="sent.target.name" />
        </div>
        <div class="link-scopes">
          <div class="k">The machine will be able to</div>
          <ul>
            <li v-for="entry in pending.allowed" :key="entry.scope">{{ entry.words }}</li>
          </ul>
        </div>
        <div v-if="fewer" class="link-fewer" data-test="fewer">
          <p class="hint bad">Your RomM account can't give the machine:</p>
          <ul>
            <li v-for="entry in pending.missing" :key="entry.scope">{{ entry.words }}</li>
          </ul>
          <label class="check"><input v-model="acceptFewer" type="checkbox"> Set it up with the rest</label>
        </div>
        <p v-if="message" class="hint bad">{{ message }}</p>
        <div class="row center">
          <button class="btn ghost" type="button" :disabled="stage === 'saving'" @click="cancel">Cancel</button>
          <button class="btn primary" type="button" data-test="approve" :disabled="!canApprove" @click="approve">
            <span v-if="stage === 'saving'" class="spinner" /><AppIcon v-else name="check" /> Set up
          </button>
        </div>
      </template>

      <template v-else-if="stage === 'done'">
        <div class="link-glyph good"><AppIcon name="check" :size="30" /></div>
        <h1 class="page-title">{{ doneName }} is {{ sent?.manage_only ? 'linked' : 'set up' }}.</h1>
        <p class="sub">It is in the machine picker at the top of the app. You can manage its games from this phone while it is online.</p>
        <div class="row center">
          <button class="btn ghost" type="button" @click="router.push('/')">Done</button>
          <button class="btn primary" type="button" data-test="manage" @click="manage">Manage its games</button>
        </div>
      </template>

      <template v-else-if="stage === 'cancelled'">
        <h1 class="page-title">Cancelled</h1>
        <p class="sub">{{ arcadeName }} shows that the phone declined. Its setup screen can show a new code.</p>
        <button class="btn" type="button" @click="router.push('/')">Done</button>
      </template>

      <template v-else-if="stage === 'signin'">
        <h1 class="page-title">Sign in first</h1>
        <p class="sub">{{ message }} Then this machine's code opens again.</p>
        <button class="btn primary" type="button" data-test="sign-in" @click="signIn">Sign in to RomM</button>
      </template>

      <template v-else>
        <h1 class="page-title">Couldn't link {{ arcadeName }}</h1>
        <p class="hint bad" data-test="link-error">{{ message }}</p>
        <div class="row center">
          <button class="btn ghost" type="button" @click="router.push('/')">Close</button>
          <button class="btn primary" type="button" @click="scanAgain"><AppIcon name="refresh" /> Scan again</button>
        </div>
      </template>
    </div>
  </div>
</template>

<style scoped>
.link-page { max-width: 560px; margin: 0 auto; padding-top: 16px; }
.link-card { display: grid; gap: 14px; padding: 22px; }
.link-card > .btn { justify-self: center; }
.link-wait { display: flex; align-items: center; gap: 10px; color: var(--muted); padding: 24px 0; justify-content: center; }
.link-form { display: grid; gap: 12px; }
.link-scopes .k { font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: .06em; }
.link-scopes ul, .link-fewer ul { margin: 6px 0 0; padding-left: 20px; display: grid; gap: 3px; font-size: 14px; }
.link-fewer { border: 1px solid color-mix(in srgb, var(--red) 35%, transparent); border-radius: 10px; padding: 10px 12px; }
.check { display: flex; gap: 8px; align-items: center; margin-top: 8px; font-size: 14px; }
.link-glyph { justify-self: center; color: var(--green); }
.row.center { justify-content: center; flex-wrap: wrap; }
</style>
