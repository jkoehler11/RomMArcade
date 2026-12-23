<script setup lang="ts">
/**
 * A linked machine, chosen in the machine picker (#626), and the games on it
 * (#627).  Everything here happens on that machine, so it has to be online:
 * offline, the page says so and its buttons are off.
 */
import { computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useConfirm } from 'primevue/useconfirm'
import type { InstalledRom, InstallJob } from '@/api/types'
import { useArcades } from '@/composables/useArcades'
import { isMoving, useMachine } from '@/composables/useMachine'
import { useToasts } from '@/composables/useToasts'
import { fmtBytes, plural } from '@/lib/format'
import AppIcon from '@/components/ui/AppIcon.vue'
import Banner from '@/components/ui/Banner.vue'

const route = useRoute()
const router = useRouter()
const toasts = useToasts()
const confirm = useConfirm()
const { arcades, loaded, load, select, forget } = useArcades()

const arcade = computed(() => arcades.value.find((entry) => entry.id === String(route.params.id)) || null)
const machine = useMachine(arcade)
const { state, status, online, problem, linkAgain, busy } = machine

const installs = computed(() => [...(state.value?.installs || [])]
  .sort((a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: 'base' })))
const jobs = computed(() => (state.value?.downloads || []).filter((job) => isMoving(job) || job.status === 'error'))
const failed = computed(() => jobs.value.some((job) => job.status === 'error'))
const chip = computed(() => ({ checking: 'Checking…', online: 'Online', offline: 'Offline' })[status.value])

function jobLine(job: InstallJob): string {
  if (job.status === 'error') return job.error || 'The install failed.'
  if (job.status === 'queued') return 'Waiting'
  if (job.status === 'extracting') return 'Unpacking'
  const size = job.total ? ` · ${fmtBytes(job.received)} of ${fmtBytes(job.total)}` : ''
  return `${Math.round(Number(job.progress || 0) * 100)}%${size}`
}

function askUninstall(entry: InstalledRom): void {
  confirm.require({
    header: `Uninstall ${entry.name}?`,
    message: `This removes the game from ${arcade.value?.name}. Its saves stay, and you can install it again.`,
    acceptLabel: 'Uninstall',
    rejectLabel: 'Keep it',
    acceptClass: 'p-button-danger',
    accept: () => { void machine.uninstall({ id: entry.rom_id, name: entry.name }) },
  })
}

async function thisPhone(): Promise<void> {
  try {
    await select('')
  } catch {
    /* the picker still reads This phone next time */
  }
  await router.push('/')
}

function askForget(): void {
  const entry = arcade.value
  if (!entry) return
  confirm.require({
    header: `Forget ${entry.name}?`,
    message: 'This phone can no longer manage it. The machine keeps its games and its RomM sign-in.',
    acceptLabel: 'Forget',
    rejectLabel: 'Keep it',
    accept: async () => {
      try {
        await forget(entry.id)
        toasts.toast(`${entry.name} is no longer on this phone.`, 'good')
        await router.push('/')
      } catch (error) {
        toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
      }
    },
  })
}

onMounted(() => {
  if (!loaded.value) void load()
})
</script>

<template>
  <div class="arcade-page">
    <template v-if="arcade">
      <header class="arcade-head">
        <div class="grow">
          <h1 class="page-title">{{ arcade.name }}</h1>
          <p class="page-sub mono">{{ state?.server || arcade.server }}</p>
        </div>
        <span class="chip" :class="{ ok: online, warn: status === 'offline' }" role="status" data-test="online">{{ chip }}</span>
      </header>

      <Banner v-if="problem" tone="warn" :title="linkAgain ? 'Link this machine again' : `Can't manage ${arcade.name} right now`" :text="problem">
        <template #action>
          <RouterLink v-if="linkAgain" class="btn small" to="/link">Scan its code</RouterLink>
          <button v-else class="btn small" type="button" @click="machine.refresh()"><AppIcon name="refresh" /> Try again</button>
        </template>
      </Banner>

      <section v-if="jobs.length" class="card arcade-list" aria-label="Downloads">
        <h2>Downloads</h2>
        <div v-for="job in jobs" :key="job.id" class="arcade-row">
          <div class="what"><b>{{ job.name || 'Game' }}</b><span :class="{ bad: job.status === 'error' }">{{ jobLine(job) }}</span></div>
          <button v-if="isMoving(job)" class="btn small ghost" type="button" :disabled="!online || Boolean(busy)" @click="machine.cancel(job)">Cancel</button>
        </div>
        <button v-if="failed" class="btn small ghost" type="button" :disabled="!online || Boolean(busy)" @click="machine.clear()">Clear finished</button>
      </section>

      <section v-if="state" class="card arcade-list" aria-label="Installed games">
        <div class="arcade-row">
          <h2 class="what">{{ installs.length ? plural(installs.length, 'game') : 'No games' }} installed</h2>
          <RouterLink class="btn small primary" to="/library"><AppIcon name="plus" /> Add games</RouterLink>
        </div>
        <p class="hint">While {{ arcade.name }} is picked at the top, Install and Play anywhere in the app happen on it.</p>
        <div v-for="entry in installs" :key="entry.rom_id" class="arcade-row" :data-rom="entry.rom_id">
          <RouterLink class="what" :to="`/game/${entry.rom_id}`">
            <b>{{ entry.name }}</b>
            <span>{{ entry.platform_name || entry.platform }}<template v-if="entry.size"> · {{ fmtBytes(entry.size) }}</template></span>
          </RouterLink>
          <button
            class="icon-btn small"
            type="button"
            title="Uninstall"
            :aria-label="`Uninstall ${entry.name}`"
            :disabled="!online || Boolean(busy)"
            @click="askUninstall(entry)"
          >
            <span v-if="busy === entry.rom_id" class="spinner" /><AppIcon v-else name="trash" :size="16" />
          </button>
        </div>
      </section>

      <div class="row center">
        <button class="btn" type="button" @click="thisPhone"><AppIcon name="arrow" /> This phone</button>
        <button class="btn ghost" type="button" @click="askForget">Forget this machine</button>
      </div>
    </template>
    <div v-else-if="loaded" class="card arcade-list">
      <p class="note">This machine is not linked to this phone.</p>
      <button class="btn" type="button" @click="thisPhone">This phone</button>
    </div>
  </div>
</template>

<style scoped>
.arcade-page { max-width: 760px; margin: 0 auto; padding-top: 16px; display: grid; gap: 16px; }
.arcade-head { display: flex; align-items: flex-start; gap: 12px; }
.arcade-head .grow { flex: 1; min-width: 0; }
.arcade-head .page-sub { overflow-wrap: anywhere; }
.arcade-list { display: grid; gap: 12px; padding: 16px; }
.arcade-list h2 { margin: 0; font-size: 16px; }
.arcade-row { display: flex; align-items: center; gap: 12px; }
.what { flex: 1; min-width: 0; display: grid; color: inherit; text-decoration: none; }
.what b { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.what span { color: var(--muted); font-size: 13px; }
.what span.bad { color: var(--bad); }
.row.center { justify-content: center; flex-wrap: wrap; }
</style>
