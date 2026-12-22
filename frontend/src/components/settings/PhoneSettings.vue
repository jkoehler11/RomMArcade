<script setup lang="ts">
/**
 * Link a phone to a machine that is set up already, and the phones that may
 * manage it.  The code works like the one in setup; the machine keeps its own
 * sign-in.
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useConfirm } from 'primevue/useconfirm'
import { api } from '@/api/client'
import type { LinkedPhone, LinkOpen, LinkStatus } from '@/api/types'
import { useToasts } from '@/composables/useToasts'
import AppIcon from '@/components/ui/AppIcon.vue'

const toasts = useToasts()
const confirm = useConfirm()
const phones = ref<LinkedPhone[]>([])
const link = ref<LinkOpen | null>(null)
const state = ref<LinkStatus | null>(null)
const opening = ref(false)
const problem = ref('')
let timer: ReturnType<typeof setTimeout> | undefined
let gone = false

const over = computed(() => ['expired', 'closed', 'failed'].includes(state.value?.phase || ''))
const minutes = computed(() => Math.max(1, Math.ceil((state.value?.expires_in ?? 600) / 60)))
const onWindows = typeof navigator !== 'undefined' && /\bWindows\b/.test(navigator.userAgent)

function said(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

async function load(): Promise<void> {
  try {
    phones.value = (await api.phones()).phones
  } catch (error) {
    problem.value = said(error)
  }
}

async function show(): Promise<void> {
  opening.value = true
  problem.value = ''
  try {
    link.value = await api.linkOpen(true)
    state.value = link.value.state
    if (gone) await hide()
    else timer = setTimeout(poll, 1000)
  } catch (error) {
    problem.value = said(error)
  } finally {
    opening.value = false
  }
}

async function poll(): Promise<void> {
  if (!link.value) return
  try {
    state.value = await api.linkStatus()
  } catch {
    /* keep showing the last state */
  }
  if (state.value?.phase === 'linked') {
    toasts.toast(`${state.value.phone || 'The phone'} can manage this machine now`, 'good')
    link.value = null
    await load()
    return
  }
  if (link.value && !over.value) timer = setTimeout(poll, 1000)
}

async function hide(): Promise<void> {
  clearTimeout(timer)
  if (!link.value) return
  link.value = null
  try {
    await api.linkClose()
  } catch {
    /* it closes by itself after ten minutes */
  }
}

function forget(phone: LinkedPhone): void {
  confirm.require({
    header: `Remove ${phone.name}?`,
    message: 'It can no longer manage this machine. Scan the code again to bring it back.',
    acceptLabel: 'Remove',
    rejectLabel: 'Keep it',
    accept: async () => {
      try {
        phones.value = (await api.phoneForget(phone.id)).phones
        toasts.toast(`${phone.name} is removed and can no longer manage this machine`, 'good')
      } catch (error) {
        toasts.toast(said(error), 'bad')
      }
    },
  })
}

function linkedOn(phone: LinkedPhone): string {
  const date = new Date(phone.linked_at)
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleDateString()
}

onMounted(load)
onBeforeUnmount(() => {
  gone = true
  void hide()
})
</script>

<template>
  <div class="card phone-settings">
    <div class="card-head">
      <div class="grow">
        <h3>Manage this machine from your phone</h3>
        <p class="sub">Scan a code with the RomMArcade app for Android, then install and uninstall games here from the phone. This machine has to be running RomMArcade, on the same network as the phone.</p>
      </div>
    </div>

    <div v-if="link" class="phone-link">
      <template v-if="!over">
        <!-- Drawn by the app itself, from its own address and key. -->
        <div class="phone-qr" role="img" :aria-label="`QR code for ${link.name}`" v-html="link.qr_svg" />
        <p class="sub">In the app, open the menu and tap Scan a machine.</p>
        <p class="hint mono">{{ link.address }} · the code works for {{ minutes }} more min</p>
      </template>
      <p v-else class="hint bad">This code expired. Show a new one to try again.</p>
      <div class="row center">
        <button v-if="over" class="btn" type="button" @click="show"><AppIcon name="refresh" /> New code</button>
        <button class="btn ghost" type="button" @click="hide">Close</button>
      </div>
    </div>
    <template v-else>
      <button class="btn primary" type="button" data-test="link-phone" :disabled="opening" @click="show">
        <span v-if="opening" class="spinner" /><AppIcon v-else name="plus" /> Link a phone
      </button>
      <p v-if="onWindows" class="hint">Windows may ask whether RomMArcade can use the network. Allow it on private networks.</p>
    </template>
    <p v-if="problem" class="hint bad" role="alert">{{ problem }}</p>

    <template v-if="phones.length">
      <div class="divider" />
      <div v-for="phone in phones" :key="phone.id" class="phone-row">
        <div class="grow"><b>{{ phone.name }}</b><span class="hint">Linked {{ linkedOn(phone) }}</span></div>
        <button class="icon-btn small" type="button" title="Remove phone" :aria-label="`Remove ${phone.name}`" @click="forget(phone)">
          <AppIcon name="trash" :size="14" />
        </button>
      </div>
    </template>
  </div>
</template>

<style scoped>
.phone-link { display: grid; justify-items: center; text-align: center; gap: 8px; }
.phone-qr { width: min(280px, 70vw); aspect-ratio: 1; padding: 10px; background: #fff; border-radius: 12px; }
.phone-qr :deep(svg) { width: 100%; height: 100%; display: block; }
.phone-row { display: flex; align-items: center; gap: 12px; padding: 8px 0; }
.phone-row .grow { flex: 1; display: grid; }
.row.center { justify-content: center; }
</style>
