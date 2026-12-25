<script setup lang="ts">
/** The RomM accounts that share this machine (#679): add one, or sign it out. */
import { computed, ref } from 'vue'
import { useConfirm } from 'primevue/useconfirm'
import Dialog from 'primevue/dialog'
import InputText from 'primevue/inputtext'
import { api } from '@/api/client'
import { useAccounts } from '@/composables/useAccounts'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import AppIcon from '@/components/ui/AppIcon.vue'

const emit = defineEmits<{ pair: []; changed: [] }>()
const status = useStatusStore()
const toasts = useToasts()
const confirm = useConfirm()
const { accounts, current, switching, use, refresh } = useAccounts()

// Until a second one is added there is no list, only whoever is signed in.
const rows = computed(() => {
  if (accounts.value.length) return accounts.value
  const user = status.server.value?.user
  return user ? [{ id: user.id ?? 0, name: user.username || '', own: false }] : []
})
const inUse = (id: number): boolean => rows.value.length === 1 || id === current.value?.id

const open = ref(false)
const username = ref('')
const password = ref('')
const adding = ref(false)
const problem = ref('')

function show(): void {
  username.value = ''
  password.value = ''
  problem.value = ''
  open.value = true
}

function said(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

async function add(): Promise<void> {
  if (adding.value) return
  if (!username.value.trim() || !password.value) {
    problem.value = 'Enter the RomM username and password of the account to add.'
    return
  }
  adding.value = true
  problem.value = ''
  try {
    await api.addAccount({ mode: 'password', username: username.value.trim(), password: password.value })
    open.value = false
    password.value = ''
    await refresh()
    emit('changed')
    toasts.toast(`Now playing as ${current.value?.name ?? username.value.trim()}`, 'good')
  } catch (error) {
    problem.value = said(error)
  } finally {
    adding.value = false
  }
}

function pair(): void {
  open.value = false
  emit('pair')
}

async function choose(id: number, name: string): Promise<void> {
  try {
    await use(id)
    emit('changed')
    toasts.toast(`Now playing as ${name}`, 'good')
  } catch (error) {
    toasts.toast(said(error), 'bad')
  }
}

function remove(id: number, name: string): void {
  confirm.require({
    message: `Sign ${name} out on this machine? Their saves and play history stay here, for when they sign in again.`,
    header: 'Remove account',
    icon: 'pi pi-exclamation-triangle',
    acceptLabel: 'Remove',
    rejectLabel: 'Cancel',
    acceptClass: 'p-button-danger',
    accept: async () => {
      try {
        await api.removeAccount(id)
        await status.load()
        toasts.toast(`${name} is signed out here`, 'good')
      } catch (error) {
        toasts.toast(said(error), 'bad')
      }
    },
  })
}
</script>

<template>
  <div class="card accounts">
    <div class="card-head">
      <div class="grow">
        <h3>Accounts</h3>
        <p class="sub">
          Everyone who plays here can sign in with their own RomM account. Games are shared. Play history and
          RetroArch saves are kept apart; other emulators still share their saves.
        </p>
      </div>
      <button class="btn small" type="button" data-test="add-account" @click="show"><AppIcon name="plus" :size="14" /> Add account</button>
    </div>
    <div class="account-rows">
      <div v-for="account in rows" :key="account.id" class="account-row">
        <span class="name">{{ account.name }}</span>
        <span v-if="inUse(account.id)" class="pillty">Playing</span>
        <template v-else>
          <button class="btn small ghost" type="button" :disabled="switching" @click="choose(account.id, account.name)">Switch</button>
          <button class="icon-btn small" type="button" title="Remove account" :aria-label="`Remove ${account.name}`" @click="remove(account.id, account.name)">
            <AppIcon name="trash" :size="14" />
          </button>
        </template>
      </div>
    </div>

    <Dialog v-model:visible="open" modal header="Add account" :style="{ width: 'min(460px, calc(100vw - 28px))' }" :draggable="false">
      <form class="add-form" @submit.prevent="add">
        <p class="hint">Sign in with the other person's RomM account. RomMArcade switches to it.</p>
        <div class="field">
          <label for="accountUser">Username</label>
          <InputText id="accountUser" v-model="username" autocomplete="off" spellcheck="false" autofocus />
        </div>
        <div class="field">
          <label for="accountPass">Password</label>
          <InputText id="accountPass" v-model="password" type="password" autocomplete="off" />
        </div>
        <p v-if="problem" class="hint bad" role="alert">{{ problem }}</p>
        <div class="row end">
          <button class="btn ghost" type="button" @click="pair">Pair with a code instead</button>
          <button class="btn primary" type="submit" :disabled="adding"><span v-if="adding" class="spinner" /> Add account</button>
        </div>
      </form>
    </Dialog>
  </div>
</template>

<style scoped>
.account-rows { display: grid; gap: 6px; }
.account-row { display: flex; align-items: center; gap: 10px; padding: 10px 12px; border: 1px solid var(--line-soft); border-radius: 10px; background: color-mix(in srgb, var(--bg) 35%, transparent); }
.account-row .name { flex: 1; min-width: 0; font-weight: 650; overflow: hidden; text-overflow: ellipsis; }
.add-form { display: grid; gap: 14px; }
.add-form p { margin: 0; }
</style>
