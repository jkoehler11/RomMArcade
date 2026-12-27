<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import Dialog from 'primevue/dialog'
import Tabs from 'primevue/tabs'
import TabList from 'primevue/tablist'
import Tab from 'primevue/tab'
import TabPanels from 'primevue/tabpanels'
import TabPanel from 'primevue/tabpanel'
import { useConfirm } from 'primevue/useconfirm'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import { machineId, machineLabel } from '@/api/machine'
import type { Core, EmulationJob, Emulator, Platform } from '@/api/types'
import { usePlatformsQuery } from '@/composables/queries'
import { useToasts } from '@/composables/useToasts'
import { useInstallSetup } from '@/composables/useInstallSetup'
import { useUpdatesStore, watchEmulationJob } from '@/composables/useUpdates'
import { fmtBytes, timeAgo } from '@/lib/format'
import { saveArtifactDate, saveArtifactEmulator, saveArtifactName, saveArtifactSize } from '@/lib/saveArtifact'
import { coresForPlatform } from '@/lib/cores'
import { OTHER_BUILD_TEXT, apkMethod, installLabel, installSource, installable, invalidateEmulatorState, jobError, notInstallableLine, uninstallable } from '@/lib/emulatorState'
import { isAndroidShell } from '@/lib/tauri'
import AppIcon from '../ui/AppIcon.vue'
import Banner from '../ui/Banner.vue'
import PlatformNameIcon from '../ui/PlatformNameIcon.vue'
import EmulatorNameIcon from '../ui/EmulatorNameIcon.vue'
import BiosManagerDialog from './BiosManagerDialog.vue'

const props = defineProps<{ visible: boolean; platform: Platform; initialTab?: string }>()
const emit = defineEmits<{ 'update:visible': [visible: boolean] }>()

const confirm = useConfirm()
const systemReady = useInstallSetup()
const toasts = useToasts()
const queryClient = useQueryClient()
const platformsQuery = usePlatformsQuery()
const updatesStore = useUpdatesStore()
const tab = ref('emulator')
const biosOpen = ref(false)
const busy = ref('')
const jobs = reactive<Record<string, EmulationJob>>({})

const slug = computed(() => props.platform.fs_slug || props.platform.slug || '')
const label = computed(() => props.platform.display_name || props.platform.name || slug.value)
const enabled = computed(() => props.visible)

const infoQuery = useQuery({
  queryKey: computed(() => keys.emulationPlatform(slug.value)),
  queryFn: () => api.emulationPlatform(slug.value),
  enabled,
  staleTime: 15_000,
})
const emulatorsQuery = useQuery({
  queryKey: computed(() => keys.emulationEmulators(slug.value)),
  queryFn: () => api.emulationEmulators(slug.value),
  enabled,
  staleTime: 15_000,
})
const updatesQuery = useQuery({
  queryKey: keys.emulatorUpdates,
  queryFn: () => api.emulatorUpdates(false),
  enabled,
  staleTime: 60_000,
})
const coresQuery = useQuery({
  queryKey: computed(() => keys.emulationCores(slug.value)),
  queryFn: () => api.emulationCores({ platform: slug.value, emulator: 'retroarch' }),
  enabled: computed(() => enabled.value && emulators.value.some((row) => row.id === 'retroarch')),
  staleTime: 15_000,
})
const savesQuery = useQuery({
  queryKey: computed(() => keys.emulationSaves(slug.value, '')),
  queryFn: () => api.emulationSaves(slug.value),
  enabled,
  staleTime: 15_000,
})
const configsQuery = useQuery({
  queryKey: computed(() => keys.emulationConfigs({ platform: slug.value })),
  queryFn: () => api.emulationConfigs({ platform: slug.value }),
  enabled,
  staleTime: 60_000,
})
const inputQuery = useQuery({
  queryKey: computed(() => keys.emulationInput(slug.value)),
  queryFn: () => api.emulationInput(slug.value),
  enabled,
  staleTime: 15_000,
})

const info = computed(() => infoQuery.data.value)
const emulators = computed<Emulator[]>(() => emulatorsQuery.data.value?.emulators || [])
const chosen = computed(() => info.value?.emulator || emulators.value.find((row) => row.installed) || null)
const installed = computed(() => emulators.value.filter((row) => row.installed))
const known = computed(() => new Set(emulators.value.map((row) => row.id)))
const platformUpdates = computed(() => (updatesQuery.data.value?.updates || []).filter((row) => known.value.has(row.emulator)))
const cores = computed(() => coresQuery.data.value)
const coreInstalled = computed<Core[]>(() => coresForPlatform(cores.value))
const corePreferred = computed<string[]>(() => (cores.value?.preferred as string[]) || [])
// Android: only RetroArch itself can add or remove its cores.
const coresByHand = computed(() => (cores.value?.can_install === false && android.value ? String(cores.value.install_note || '') : ''))
const coreMissing = computed<string[]>(() => (cores.value?.missing as string[]) || [])
const saves = computed(() => savesQuery.data.value || {})
const configs = computed(() => configsQuery.data.value?.configs || [])
const input = computed(() => inputQuery.data.value)

// Each tab answers one question with one box, so a tab can never look empty
// when it is merely still reading.
const biosRequired = computed(() => Boolean(info.value?.bios))
const biosMissing = computed(() => Number((info.value?.bios as Record<string, unknown> | undefined)?.required_missing || 0))
const biosTone = computed<'ok' | 'warn' | 'info'>(() => (!biosRequired.value ? 'info' : biosMissing.value ? 'warn' : 'ok'))
const biosText = computed(() => {
  if (!biosRequired.value) return 'No BIOS is required for this platform.'
  if (!biosMissing.value) return 'Every required BIOS file is on this machine.'
  return `${biosMissing.value} required BIOS file${biosMissing.value === 1 ? '' : 's'} missing.`
})
const padCount = computed(() => input.value?.pads?.length || 0)
const controllerText = computed(() => (padCount.value
  ? `${padCount.value} pad${padCount.value === 1 ? '' : 's'} detected.`
  : input.value?.reason || 'No pad is connected.'))
const controllerTone = computed<'ok' | 'warn' | 'info'>(() => (padCount.value ? 'ok' : input.value?.supported === false ? 'info' : 'warn'))

function busyKey(value: string): boolean {
  return busy.value === value
}

async function refreshAll(): Promise<void> {
  await Promise.all([
    infoQuery.refetch(),
    emulatorsQuery.refetch(),
    savesQuery.refetch(),
    inputQuery.refetch(),
    platformsQuery.refetch(),
    queryClient.invalidateQueries({ queryKey: keys.platforms }),
    queryClient.invalidateQueries({ queryKey: keys.emulation }),
  ])
  // A launcher, a core or an emulator version just changed: the game pages
  // hold their own copy of the mapping and must not keep the old answer.
  invalidateEmulatorState(queryClient)
}

async function choose(row: Emulator): Promise<void> {
  busy.value = `choose-${row.id}`
  try {
    await api.emulationChooseEmulator(slug.value, row.id)
    toasts.toast(`This platform now launches with ${row.name}`, 'good')
    await refreshAll()
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    busy.value = ''
  }
}

let waitingForStore = false

function refreshWhenBackFromStore(): void {
  if (waitingForStore) return
  waitingForStore = true
  const onVisible = () => {
    if (document.hidden) return
    waitingForStore = false
    document.removeEventListener('visibilitychange', onVisible)
    void refreshAll()
  }
  document.addEventListener('visibilitychange', onVisible)
}

async function install(row: Emulator, own = false): Promise<void> {
  // `own`: the emulator's own build, downloaded here. A TV has it as a second way.
  const method = own ? apkMethod(row) : (row.install_methods || []).find((entry) => entry.applicable && entry.available)
  if (!method) {
    const source = installSource(row, android.value)
    if (source) {
      try {
        await api.androidOpenUrl(source)
        toasts.toast(
          `Install ${row.name} from ${installLabel(row, android.value)}. The list refreshes when you come back.`,
          'info',
        )
        refreshWhenBackFromStore()
      } catch (error) {
        toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
      }
      return
    }
    toasts.toast(`No install method is available for ${row.name} on ${machineLabel.value}.`, 'bad')
    return
  }
  if (!(await systemReady(row.name, method))) return
  busy.value = `install-${row.id}`
  try {
    const result = await api.emulationInstall({ emulator: row.id, method: method.id, dry_run: false })
    jobs[row.id] = result.job
    const job = await watchEmulationJob(result.job.id, (tick) => { jobs[row.id] = tick })
    if (job?.state === 'succeeded') {
      toasts.toast(`${row.name} installed`, 'good')
      await refreshAll()
    } else if (job?.state === 'failed') {
      toasts.toast(own ? jobError(job, 'The install failed.') : `${row.name} install failed`, 'bad', 7000)
    }
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    busy.value = ''
  }
}

function uninstall(row: Emulator): void {
  confirm.require({
    message: `Remove ${row.name} from ${machineLabel.value}? Its saves and settings stay where they are.`,
    header: `Uninstall ${row.name}`,
    icon: 'pi pi-exclamation-triangle',
    acceptLabel: 'Uninstall',
    rejectLabel: 'Cancel',
    acceptClass: 'p-button-danger',
    accept: async () => {
      busy.value = `uninstall-${row.id}`
      try {
        const installRow = row.installs?.[0]
        await api.emulationUninstall({ emulator: row.id, kind: installRow?.kind || '' })
        toasts.toast(`${row.name} uninstalled`, 'good')
        await refreshAll()
      } catch (error) {
        toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
      } finally {
        busy.value = ''
      }
    },
  })
}

async function update(row: { emulator: string; name?: string; app_id?: string | null; path?: string | null }): Promise<void> {
  busy.value = `update-${row.emulator}`
  try {
    const job = await updatesStore.startEmulatorUpdate(row.emulator, row.app_id || row.path || '')
    if (job?.state === 'succeeded') {
      toasts.toast(`${row.name || row.emulator} updated`, 'good')
      await refreshAll()
    } else if (job?.state === 'failed') {
      toasts.toast(`${row.name || row.emulator} update failed`, 'bad', 7000)
    }
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    busy.value = ''
  }
}

async function installCore(core: string): Promise<void> {
  busy.value = `core-${core}`
  try {
    await api.emulationCoreInstall({ platform: slug.value, core, emulator: 'retroarch', allow_download: true })
    toasts.toast(`${core} core installed`, 'good')
    await coresQuery.refetch()
    invalidateEmulatorState(queryClient)
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    busy.value = ''
  }
}

async function removeCore(core: string): Promise<void> {
  busy.value = `core-${core}`
  try {
    await api.emulationCoreUninstall({ platform: slug.value, core, emulator: 'retroarch' })
    toasts.toast(`${core} core removed`, 'good')
    await coresQuery.refetch()
    invalidateEmulatorState(queryClient)
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    busy.value = ''
  }
}

async function setupController(): Promise<void> {
  busy.value = 'input'
  try {
    await api.emulationPrepareInput(slug.value)
    toasts.toast('Controller profile written and selected', 'good')
    await inputQuery.refetch()
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    busy.value = ''
  }
}

watch(() => props.visible, (open) => {
  if (!open) return
  // Opening on a specific tab is how the game page's "Install a core" banner
  // lands on Cores; asking someone to find the tab themselves is the part they
  // already failed.  A plain open still starts on the overview.
  tab.value = props.initialTab || 'emulator'
  void Promise.all([infoQuery.refetch(), emulatorsQuery.refetch(), updatesQuery.refetch(), savesQuery.refetch(), inputQuery.refetch()])
})
// A linked machine installs by its own methods, not this phone's.
const android = computed(() => isAndroidShell() && !machineId.value)
</script>

<template>
  <Dialog
    :visible="visible"
    modal
    :style="{ width: 'min(920px, calc(100vw - 28px))' }"
    :draggable="false"
    @update:visible="emit('update:visible', $event)"
  >
    <template #header>
      <div class="dialog-title name-line">
        <PlatformNameIcon :platform="platform" :size="22" />
        <span>Emulator · {{ label }}</span>
      </div>
    </template>
    <p class="sub" style="margin-top:0">
      This system's emulator, updates, controller, cores, BIOS and configs. The whole machine lives on
      the Emulators page.
    </p>

    <div v-if="infoQuery.isPending.value" class="skel" style="height:150px;border-radius:16px" />

    <Tabs v-else v-model:value="tab">
      <TabList>
        <Tab value="emulator">Emulator</Tab>
        <Tab value="updates">Updates</Tab>
        <Tab v-if="emulators.some((row) => row.id === 'retroarch')" value="cores">Cores</Tab>
        <Tab value="bios">BIOS</Tab>
        <Tab value="saves">Saves</Tab>
        <Tab value="controller">Controller</Tab>
        <Tab value="configs">Configs</Tab>
      </TabList>
      <TabPanels>
        <TabPanel value="emulator">
          <div class="card">
            <div class="card-head">
              <div class="grow">
                <h3 class="name-line"><PlatformNameIcon :platform="platform" :size="20" /><span>Launching {{ label }}</span></h3>
                <p class="sub">
                  {{ chosen
                    ? `${chosen.name}${chosen.installed ? '' : ' (not installed)'} is the emulator EmuLibrary hands this system's games to${chosen.core ? ` · core ${chosen.core}` : ''}.`
                    : 'No emulator is registered for this system, so nothing can launch yet.' }}
                </p>
              </div>
              <span class="chip" :class="installed.length ? 'ok' : 'warn'">
                {{ installed.length }} of {{ emulators.length }} installed
              </span>
            </div>
            <div v-if="installed.length" class="launcher-chips">
              <span v-for="row in installed" :key="row.id" class="launcher-chip" :class="{ ready: row.id === chosen?.id }">
                <EmulatorNameIcon :id="row.id" :name="row.name" :size="15" />
                <span>{{ row.name }}</span>
              </span>
            </div>
            <Banner
              v-else-if="emulators.length"
              tone="warn"
              compact
              text="Install one below to make this platform playable."
            />
          </div>

          <div class="card" style="margin-top:14px">
            <div class="card-head">
              <div class="grow">
                <h3 class="name-line"><PlatformNameIcon :platform="platform" :size="20" /><span>Emulators for {{ label }}</span></h3>
                <p class="sub">{{ emulators.length }} known for this platform on this machine.</p>
              </div>
              <button class="btn small ghost" type="button" @click="emulatorsQuery.refetch()"><AppIcon name="refresh" /> Refresh</button>
            </div>
            <div v-if="emulators.length" class="emu-rows">
              <div v-for="row in emulators" :key="row.id" class="emu-row">
                <div class="grow">
                  <div class="emu-name name-line"><EmulatorNameIcon :id="row.id" :name="row.name" :size="20" /><span>{{ row.name }}</span></div>
                  <div class="note">
                    {{ row.installed ? 'Installed' : 'Not installed' }}
                    <template v-if="row.installs?.[0]?.kind"> · {{ row.installs[0].kind }}<template v-if="row.installs[0].scope"> ({{ row.installs[0].scope }})</template></template>
                  </div>
                  <div v-if="jobs[row.id] && !['succeeded', 'failed', 'canceled', 'cancelled'].includes(jobs[row.id]!.state)" class="update-progress">
                    <i :style="{ width: `${Math.max(4, Number(jobs[row.id]!.progress || 0))}%` }" />
                  </div>
                  <div v-if="row.other_build" class="note" data-test="other-build">{{ OTHER_BUILD_TEXT }}</div>
                  <template v-if="row.installed">
                    <div v-for="step in row.setup || []" :key="step" class="note" data-test="setup-step">{{ step }}</div>
                  </template>
                  <Banner
                    v-if="jobs[row.id]?.state === 'failed'"
                    tone="bad"
                    compact
                    :text="jobError(jobs[row.id], 'The install failed.')"
                  />
                </div>
                <div class="row">
                  <button
                    v-if="row.installed && chosen?.id !== row.id"
                    class="btn small"
                    type="button"
                    :disabled="Boolean(busy)"
                    @click="choose(row)"
                  >
                    Use
                  </button>
                  <span v-else-if="row.installed" class="chip ok">In use</span>
                  <button v-if="uninstallable(row)" class="btn small danger" type="button" :disabled="Boolean(busy)" @click="uninstall(row)">
                    Uninstall
                  </button>
                  <span v-else-if="!row.installed && !installable(row, android)" class="note" data-test="no-install">{{ notInstallableLine(android, row) }}</span>
                  <template v-else-if="!row.installed">
                    <button v-if="installSource(row, android) || !apkMethod(row)" class="btn small primary" type="button" :disabled="Boolean(busy)" @click="install(row)">
                      <AppIcon name="download" /> {{ installLabel(row, android) }}
                    </button>
                    <button v-if="apkMethod(row)" class="btn small" type="button" data-test="install-apk" :disabled="Boolean(busy)" @click="install(row, true)">
                      <AppIcon name="download" /> Install
                    </button>
                  </template>
                </div>
              </div>
            </div>
            <Banner v-else tone="warn" compact text="No emulator is registered for this platform." />
          </div>
        </TabPanel>

        <TabPanel value="updates">
          <div class="card">
            <div class="card-head">
              <div class="grow">
                <h3>Updates for this platform</h3>
                <p class="sub">Newer releases from the emulators' own channels.</p>
              </div>
              <button class="btn small ghost" type="button" :disabled="updatesQuery.isFetching.value" @click="updatesQuery.refetch()"><AppIcon name="refresh" /> Check</button>
            </div>
            <Banner v-if="updatesQuery.isPending.value" tone="info" compact text="Checking…" />
            <Banner v-else-if="!platformUpdates.length" tone="ok" compact>
              Nothing pending<template v-if="updatesQuery.data.value?.checked_at">; checked {{ timeAgo(updatesQuery.data.value.checked_at) }}</template>.
            </Banner>
            <div v-for="row in platformUpdates" :key="row.emulator" class="update-row">
              <div class="grow">
                <div class="t name-line"><EmulatorNameIcon :id="row.emulator" :name="row.name" :size="18" /><span>{{ row.name || row.emulator }}</span></div>
                <div class="s">{{ row.kind === 'appimage' ? 'AppImage' : row.kind }} · {{ row.current_version && row.latest_version ? `${row.current_version} → ${row.latest_version}` : row.latest_version ? `installed build → ${row.latest_version}` : 'a newer release is published' }}</div>
                <Banner
                  v-if="jobs[row.emulator]?.state === 'failed'"
                  tone="bad"
                  compact
                  :text="jobError(jobs[row.emulator], 'The update failed.')"
                />
              </div>
              <button class="btn small primary" type="button" :disabled="Boolean(busy)" @click="update(row)">
                <AppIcon name="download" /> Update
              </button>
            </div>
          </div>
        </TabPanel>

        <TabPanel v-if="emulators.some((row) => row.id === 'retroarch')" value="cores">
          <div class="card">
            <div class="card-head">
              <div class="grow">
                <h3>RetroArch cores</h3>
                <p class="sub">
                  <template v-if="corePreferred.length">The preferred core for {{ label }} is {{ cores?.platform_core || 'not chosen' }}. {{ coresByHand || 'Missing cores can be downloaded from the Libretro buildbot.' }}</template>
                  <template v-else>No RetroArch core is registered for {{ label }}.</template>
                </p>
              </div>
            </div>
            <Banner v-if="coresQuery.isPending.value" tone="info" compact text="Reading the core directory…" />
            <template v-else>
              <div v-if="coreMissing.length" class="core-list">
                <div v-for="core in coreMissing" :key="core" class="core-row">
                  <span>{{ core }}</span>
                  <span v-if="coresByHand" class="note">Not installed</span>
                  <button v-else class="btn small" type="button" :disabled="Boolean(busy)" @click="installCore(core)">
                    <AppIcon name="download" /> {{ busyKey(`core-${core}`) ? 'Installing…' : 'Install' }}
                  </button>
                </div>
              </div>
              <div class="core-list" style="margin-top:8px">
                <div v-for="core in coreInstalled" :key="core.name" class="core-row">
                  <span>{{ core.name }}<span v-if="corePreferred.includes(core.name)" class="chip" style="margin-left:8px">preferred</span></span>
                  <button v-if="!coresByHand" class="btn small ghost" type="button" :disabled="Boolean(busy)" @click="removeCore(core.name)">Remove</button>
                </div>
              </div>
              <Banner
                v-if="!coreInstalled.length && !coreMissing.length"
                tone="info"
                compact
                text="No cores were found for this platform."
              />
            </template>
          </div>
        </TabPanel>

        <TabPanel value="bios">
          <div class="card">
            <div class="card-head">
              <div class="grow">
                <h3>BIOS</h3>
                <p class="sub">The files this system's emulator needs before a game will boot.</p>
              </div>
              <button class="btn small" type="button" @click="biosOpen = true"><AppIcon name="folder" /> Open BIOS manager</button>
            </div>
            <Banner
              v-if="infoQuery.isPending.value"
              tone="info"
              compact
              text="Reading what this system needs…"
            />
            <Banner v-else :tone="biosTone" compact :text="biosText" />
          </div>
        </TabPanel>

        <TabPanel value="saves">
          <div class="card">
            <div class="card-head">
              <div class="grow">
                <h3>Saves on this machine</h3>
                <p class="sub">What the emulator writes for {{ label }}.</p>
              </div>
            </div>
            <Banner v-if="savesQuery.isPending.value" tone="info" compact text="Reading save folders…" />
            <Banner
              v-else-if="!(saves.saves as unknown[])?.length"
              tone="info"
              compact
              text="No save files were found for this platform."
            />
            <div v-for="(row, index) in ((saves.saves as Array<Record<string, unknown>>) || [])" :key="index" class="file-row">
              <span class="n" :title="String(row.path || '')">{{ saveArtifactName(row) }}</span>
              <span>{{ saveArtifactEmulator(row) }}</span>
              <span>{{ fmtBytes(saveArtifactSize(row)) }}</span>
              <span :title="String(row.mtime || '')">{{ saveArtifactDate(row) }}</span>
            </div>
          </div>
        </TabPanel>

        <TabPanel value="controller">
          <div class="card">
            <div class="card-head">
              <div class="grow">
                <h3>Controller</h3>
                <p class="sub">The pad this system's emulator will read.</p>
              </div>
              <button v-if="input?.supported !== false" class="btn small" type="button" :disabled="Boolean(busy)" @click="setupController">
                <AppIcon name="settings" /> Set up controller
              </button>
            </div>
            <Banner
              v-if="inputQuery.isPending.value"
              tone="info"
              compact
              text="Reading the controller setup…"
            />
            <Banner v-else :tone="controllerTone" compact :text="controllerText" />
            <div v-for="pad in input?.pads || []" :key="pad.guid || pad.name" class="file-row">
              <span class="n">{{ pad.name }}</span>
              <span>{{ pad.connected ? 'connected' : 'disconnected' }}</span>
            </div>
            <p v-if="input?.settings_file" class="note">Settings: {{ input.settings_file }}</p>
          </div>
        </TabPanel>

        <TabPanel value="configs">
          <div class="card">
            <div class="card-head">
              <div class="grow">
                <h3>Named configs</h3>
                <p class="sub">EmuLibrary's curated configurations for this platform.</p>
              </div>
            </div>
            <Banner v-if="configsQuery.isPending.value" tone="info" compact text="Reading configs…" />
            <Banner v-else-if="!configs.length" tone="info" compact text="No named config applies here." />
            <div v-for="config in configs" :key="config.id" class="config-row">
              <div class="t">{{ config.name }}</div>
              <div class="s">{{ config.description }}</div>
            </div>
          </div>
        </TabPanel>
      </TabPanels>
    </Tabs>

    <BiosManagerDialog v-model:visible="biosOpen" :platform="platform" />
  </Dialog>
</template>

<style scoped>
.card { border: 1px solid var(--line); border-radius: 14px; background: color-mix(in srgb, var(--panel) 60%, transparent); padding: 16px; }
.card-head { display: flex; align-items: flex-start; gap: 16px; margin-bottom: 10px; }
.card-head h3 { margin: 0 0 3px; font-size: 16px; }
.emu-rows { display: grid; gap: 4px; }
.emu-row { display: flex; align-items: center; gap: 12px; padding: 10px 0; border-top: 1px solid var(--line-soft); }
.emu-name { font-weight: 650; }
.core-list { display: grid; gap: 4px; }
.core-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 7px 0; border-top: 1px solid var(--line-soft); }
.config-row { padding: 8px 0; border-top: 1px solid var(--line-soft); }
.config-row .t { font-weight: 600; }
.config-row .s { color: var(--muted); font-size: 13px; }
/* One box per state, so a tab never prints bare prose. It starts flush under
   the card head that introduces it, and keeps a gap only where a list or the
   head's own description precedes it. */
.card :deep(.bios-banner) { margin: 0; }
.card :deep(.grow > .bios-banner) { margin-top: 8px; }
.card :deep(.launcher-chips + .bios-banner) { margin-top: 8px; }
</style>
