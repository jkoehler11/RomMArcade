<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { useConfirm } from 'primevue/useconfirm'
import Select from 'primevue/select'
import InputText from 'primevue/inputtext'
import ToggleSwitch from 'primevue/toggleswitch'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import { machineId, machineLabel } from '@/api/machine'
import type { EmulationJob, Emulator, Platform } from '@/api/types'
import { usePlatformsQuery } from '@/composables/queries'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { useInstallSetup } from '@/composables/useInstallSetup'
import { useUpdatesStore, watchEmulationJob } from '@/composables/useUpdates'
import { fmtBytes, fmtMinutes, timeAgo } from '@/lib/format'
import { saveArtifactDate, saveArtifactEmulator, saveArtifactName, saveArtifactSize } from '@/lib/saveArtifact'
import { coresForPlatform } from '@/lib/cores'
import { apkMethod, installLabel, installSource, installable, invalidateEmulatorState, jobError, notInstallableLine, uninstallQuestion, uninstallable } from '@/lib/emulatorState'
import { androidSignInStep } from '@/lib/achievementsSignIn'
import { isAndroidShell } from '@/lib/tauri'
import AppIcon from '@/components/ui/AppIcon.vue'
import Banner from '@/components/ui/Banner.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import PageSkeleton from '@/components/ui/PageSkeleton.vue'
import EmulatorNameIcon from '@/components/ui/EmulatorNameIcon.vue'
import PlatformNameIcon from '@/components/ui/PlatformNameIcon.vue'

const status = useStatusStore()
const toasts = useToasts()
const confirm = useConfirm()
const systemReady = useInstallSetup()
const queryClient = useQueryClient()
const updates = useUpdatesStore()
const platformsQuery = usePlatformsQuery()
const route = useRoute()
const router = useRouter()

const gamePlatforms = computed(() => platformsQuery.platforms.value.filter((platform) => platform.is_game_platform !== false))
const selected = ref('')
const busy = ref('')
const jobs = reactive<Record<string, EmulationJob>>({})
const routeSlug = computed(() => String(route.query.platform || ''))
/**
 * The address wins: a game's "Manage emulator" link arrives as
 * `/emulators?platform=psx`, and the page opens inspecting that platform
 * instead of asking the person to find it again in the dropdown.  Watching
 * rather than reading once keeps a second link click working while the page
 * is already open, and a platform this library does not have falls back to
 * the provider's own default.
 */
function adoptRoutePlatform(): void {
  const slug = routeSlug.value.trim()
  if (!slug) return
  const found = gamePlatforms.value.find((platform) =>
    (platform.fs_slug || platform.slug) === slug || platform.slug === slug)
  if (found) selected.value = found.fs_slug || found.slug
}
watch([routeSlug, gamePlatforms], adoptRoutePlatform, { immediate: true })
const platformSlug = computed(() => selected.value
  || gamePlatforms.value.find((platform) => platform.local?.path)?.fs_slug
  || gamePlatforms.value[0]?.fs_slug
  || '')
const selectedPlatform = computed<Platform | null>(() => gamePlatforms.value.find((platform) =>
  (platform.fs_slug || platform.slug) === platformSlug.value || platform.slug === platformSlug.value) || null)
const platformName = computed(() => selectedPlatform.value?.display_name || selectedPlatform.value?.name || platformSlug.value)
function platformFor(slug: string): Platform | null {
  return gamePlatforms.value.find((platform) => (platform.fs_slug || platform.slug) === slug || platform.slug === slug) || null
}
const platformOptions = computed(() => gamePlatforms.value.map((platform) => ({
  label: `${platform.display_name || platform.name}${platform.game_count ? ` · ${platform.game_count} games` : ''}`,
  value: platform.fs_slug || platform.slug,
})))

const emulationQuery = useQuery({
  queryKey: keys.emulation,
  queryFn: () => api.emulation(),
  staleTime: 30_000,
})
const emulatorsQuery = useQuery({
  queryKey: computed(() => keys.emulationEmulators(platformSlug.value)),
  queryFn: () => api.emulationEmulators(platformSlug.value),
  enabled: computed(() => Boolean(platformSlug.value)),
  staleTime: 20_000,
})
const layoutQuery = useQuery({
  queryKey: ['emulation', 'layout'],
  queryFn: () => api.emulationLayout(),
  staleTime: 60_000,
})
const cheevosQuery = useQuery({
  queryKey: keys.cheevos,
  queryFn: () => api.cheevos(),
  enabled: computed(() => Boolean(emulationQuery.data.value?.emulibrary?.available)),
  staleTime: 60_000,
})
const coresQuery = useQuery({
  queryKey: computed(() => keys.emulationCores(platformSlug.value)),
  queryFn: () => api.emulationCores({ platform: platformSlug.value, emulator: 'retroarch' }),
  enabled: computed(() => Boolean(platformSlug.value) && Boolean(emulatorsQuery.data.value?.emulators.some((row) => row.id === 'retroarch'))),
  staleTime: 20_000,
})
const biosQuery = useQuery({
  queryKey: computed(() => keys.emulationBios(platformSlug.value, '')),
  queryFn: () => api.emulationBios(platformSlug.value),
  enabled: computed(() => Boolean(platformSlug.value)),
  staleTime: 20_000,
})
const savesQuery = useQuery({
  queryKey: computed(() => keys.emulationSaves(platformSlug.value, '')),
  queryFn: () => api.emulationSaves(platformSlug.value),
  enabled: computed(() => Boolean(platformSlug.value)),
  staleTime: 20_000,
})
const configsQuery = useQuery({
  queryKey: computed(() => keys.emulationConfigs({ platform: platformSlug.value })),
  queryFn: () => api.emulationConfigs({ platform: platformSlug.value }),
  enabled: computed(() => Boolean(platformSlug.value)),
  staleTime: 60_000,
})

const emulation = computed(() => emulationQuery.data.value)
const library = computed(() => emulation.value?.emulibrary || null)
const available = computed(() => Boolean(library.value?.available))
const enabled = computed(() => emulation.value?.enabled !== false)
const emulators = computed<Emulator[]>(() => emulatorsQuery.data.value?.emulators || [])
const installed = computed(() => emulators.value.filter((row) => row.installed))
const layout = computed(() => layoutQuery.data.value)
const cheevos = computed(() => cheevosQuery.data.value)
const accounts = computed(() => cheevos.value?.accounts || [])
const unsupported = computed(() => cheevos.value?.unsupported || [])
const storedAccount = computed(() => cheevos.value?.account || {})
const cores = computed(() => coresQuery.data.value)
const platformCores = computed(() => coresForPlatform(cores.value))
const bios = computed(() => biosQuery.data.value)
const saves = computed(() => savesQuery.data.value || {})
const configs = computed(() => configsQuery.data.value?.configs || [])

const biosReady = computed(() => Boolean((bios.value as Record<string, unknown> | undefined)?.ready))
/** The emulator a Play on this platform starts, as the library list reports it. */
const inUse = computed(() => String(selectedPlatform.value?.local?.launcher || ''))
// A machine that has been played on holds hundreds of saves; the first screen
// of them answers "are they here", and the rest is one press away.
const SAVES_SHOWN = 8
const allSaves = ref(false)
const saveRows = computed(() => (saves.value.saves as Array<Record<string, unknown>> | undefined) || [])
const shownSaves = computed(() => (allSaves.value ? saveRows.value : saveRows.value.slice(0, SAVES_SHOWN)))
watch(platformSlug, () => { allSaves.value = false })

function kindName(kind: string): string {
  return ({ appimage: 'AppImage', flatpak: 'Flatpak', native: 'system install' } as Record<string, string>)[kind] || kind
}

const cheevosUser = ref('')
const cheevosPassword = ref('')
const cheevosHardcore = ref(false)
const layoutPreset = ref('')
const layoutRoot = ref('')

const chosenPreset = computed(() => (layout.value?.presets || []).find((preset) => preset.id === layoutPreset.value))

const emulatorUpdates = computed(() => {
  const known = new Set(emulators.value.map((row) => row.id))
  return (updates.emulatorUpdates.value?.updates || []).filter((row) => known.has(row.emulator))
})

function selectPlatform(value: string): void {
  selected.value = value
  // Writing the choice back into the address keeps the page shareable and
  // makes "back" return to the platform that was being inspected.
  void router.replace({ query: { ...route.query, platform: value } })
}

async function setEnabled(value: boolean): Promise<void> {
  const config = status.config.value
  if (!config) return
  try {
    await status.saveConfig({ ...config, emulation: { ...(config.emulation || {}), enabled: value } })
    await status.refreshStatus()
    await queryClient.invalidateQueries({ queryKey: keys.emulation })
    await queryClient.invalidateQueries({ queryKey: keys.platforms })
    toasts.toast(value ? 'Emulator management is on' : 'Emulator management is off. You can still browse.', 'good')
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  }
}

async function refreshAll(): Promise<void> {
  await Promise.all([
    emulationQuery.refetch(),
    emulatorsQuery.refetch(),
    platformsQuery.refetch(),
    queryClient.invalidateQueries({ queryKey: keys.platforms }),
  ])
  // Installing or removing an emulator moves `launcher_ready` on every game
  // page for its platforms; the panel's own queries do not carry that.
  invalidateEmulatorState(queryClient)
}

async function choose(row: Emulator): Promise<void> {
  busy.value = `choose-${row.id}`
  try {
    await api.emulationChooseEmulator(platformSlug.value, row.id)
    toasts.toast(`${platformName.value} now launches with ${row.name}`, 'good')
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
    message: uninstallQuestion(row, machineLabel.value),
    header: `Uninstall ${row.name}`,
    icon: 'pi pi-exclamation-triangle',
    acceptLabel: 'Uninstall',
    rejectLabel: 'Cancel',
    acceptClass: 'p-button-danger',
    accept: async () => {
      busy.value = `uninstall-${row.id}`
      try {
        await api.emulationUninstall({ emulator: row.id, kind: row.installs?.[0]?.kind || '' })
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

async function saveLayout(): Promise<void> {
  if (!layout.value) return
  busy.value = 'layout'
  try {
    await api.setEmulationLayout({
      preset: layoutPreset.value || layout.value.requested_preset || layout.value.preset,
      root: layoutRoot.value.trim(),
      create: true,
    })
    await layoutQuery.refetch()
    await refreshAll()
    await queryClient.invalidateQueries({ queryKey: keys.installs })
    toasts.toast('Folders saved', 'good')
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
  } finally {
    busy.value = ''
  }
}

function hydrateLayout(): void {
  if (!layout.value) return
  layoutPreset.value = layout.value.requested_preset || layout.value.preset || ''
  layoutRoot.value = layout.value.root || ''
}

function signIn(emulator = ''): void {
  void (async () => {
    if (!cheevosUser.value.trim()) {
      toasts.toast('Enter your RetroAchievements username.', 'bad')
      return
    }
    if (!cheevosPassword.value && !storedAccount.value.token_set) {
      toasts.toast('Enter your RetroAchievements password.', 'bad')
      return
    }
    busy.value = `cheevos-${emulator || 'all'}`
    try {
      const result = await api.cheevosLogin({
        username: cheevosUser.value.trim(),
        password: cheevosPassword.value,
        hardcore: cheevosHardcore.value,
        ...(emulator ? { emulator } : {}),
      })
      const written = Number((result as Record<string, unknown>).written ?? 0)
      const errors = Number((result as Record<string, unknown>).errors ?? 0)
      const who = result.account?.username || cheevosUser.value.trim()
      if (errors) toasts.toast(`${who} signed in to ${written} emulator${written === 1 ? '' : 's'}; ${errors} could not be written`, 'bad', 7000)
      else toasts.toast(`${who} signed in${emulator ? '' : ` to ${written} emulator${written === 1 ? '' : 's'}`}. Restart an open emulator to pick it up`, 'good', 6500)
      cheevosPassword.value = ''
      await cheevosQuery.refetch()
      await refreshAll()
    } catch (error) {
      toasts.toast(error instanceof Error ? error.message : String(error), 'bad', 7000)
    } finally {
      busy.value = ''
    }
  })()
}

function signOut(emulator: string, forget = false): void {
  void (async () => {
    busy.value = `cheevos-${emulator || 'forget'}`
    try {
      await api.cheevosLogout(emulator, forget)
      toasts.toast(forget ? 'RetroAchievements account forgotten' : `Signed out of ${emulator}`, 'good')
      await cheevosQuery.refetch()
      await refreshAll()
    } catch (error) {
      toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
    } finally {
      busy.value = ''
    }
  })()
}

function hydrateCheevos(): void {
  const signed = accounts.value.find((row) => row.signed_in)
  cheevosUser.value = storedAccount.value.username || signed?.username || ''
}

function installCore(core: string): void {
  void (async () => {
    busy.value = `core-${core}`
    try {
      await api.emulationCoreInstall({ platform: platformSlug.value, core, emulator: 'retroarch', allow_download: true })
      toasts.toast(`${core} core installed`, 'good')
      await coresQuery.refetch()
      invalidateEmulatorState(queryClient)
    } catch (error) {
      toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
    } finally {
      busy.value = ''
    }
  })()
}

function removeCore(core: string): void {
  void (async () => {
    busy.value = `core-${core}`
    try {
      await api.emulationCoreUninstall({ platform: platformSlug.value, core, emulator: 'retroarch' })
      toasts.toast(`${core} core removed`, 'good')
      await coresQuery.refetch()
      invalidateEmulatorState(queryClient)
    } catch (error) {
      toasts.toast(error instanceof Error ? error.message : String(error), 'bad')
    } finally {
      busy.value = ''
    }
  })()
}

const checkingUpdates = computed(() => updates.emulatorUpdatesLoading.value)

async function checkUpdates(): Promise<void> {
  await updates.loadEmulatorUpdates(true)
  const data = updates.emulatorUpdates.value
  if (data?.error) {
    toasts.toast(`Emulator update check failed: ${data.error}`, 'bad', 7000)
    return
  }
  const count = data?.updates?.length || 0
  toasts.toast(
    count
      ? `${count} emulator update${count === 1 ? '' : 's'} available`
      : 'Every emulator is on its latest release',
    count ? 'info' : 'good',
    5500,
  )
}

// Keep the editable layout and account in step with the answers the service gave.
watch(layout, hydrateLayout, { immediate: true })
watch(accounts, hydrateCheevos, { immediate: true })
// A linked machine installs by its own methods, not this phone's.
const android = computed(() => isAndroidShell() && !machineId.value)
</script>

<template>
  <PageSkeleton v-if="emulationQuery.isPending.value" :cards="0" :rows="8" />
  <template v-else>
    <PageHeader
      eyebrow="On this machine"
      title="Emulators"
      sub="What each platform plays with, and where its files are kept."
    >
      <template #actions>
        <span class="chip" :class="available ? 'ok' : 'warn'">
          {{ available ? `EmuLibrary ${library?.version || ''}` : 'EmuLibrary unavailable' }}
        </span>
        <button class="btn small ghost" type="button" :disabled="checkingUpdates" @click="checkUpdates">
          <span v-if="checkingUpdates" class="spinner" />
          <AppIcon v-else name="download" />
          {{ checkingUpdates ? 'Checking…' : 'Check for updates' }}
        </button>
      </template>
    </PageHeader>

    <Banner v-if="!available" tone="warn" title="EmuLibrary didn't load." :text="emulation?.reason || 'Installs and Play are off. Install RomMArcade again. If it still fails, Service log in Settings, About has the reason.'" />
    <div class="emu-status">
      <div class="glyph"><AppIcon name="chip" :size="22" /></div>
      <div class="txt">
        <div class="t">Emulator management is {{ enabled ? 'on' : 'off' }}</div>
        <div class="s">
          <template v-if="!enabled">You can browse the library. Installing and playing games is off.</template>
          <template v-else-if="available">{{ library?.os?.label || 'This host' }} · {{ library?.catalog?.platforms || 0 }} platforms · {{ library?.catalog?.emulators || 0 }} emulators<template v-if="library?.native_version && library?.native_version !== library?.version"> · native core {{ library?.native_version }}</template></template>
          <template v-else>EmuLibrary is not available.</template>
        </div>
      </div>
      <ToggleSwitch :model-value="enabled" aria-label="Emulator management" @update:model-value="setEnabled" />
    </div>

    <div class="settings-body">
      <div class="platform-bar">
        <label for="emuPlatform">Platform</label>
        <Select
          :model-value="platformSlug"
          :options="platformOptions"
          option-label="label"
          option-value="value"
          input-id="emuPlatform"
          aria-label="Platform to inspect"
          class="platform-select"
          filter
          filter-placeholder="Find a platform"
          @update:model-value="selectPlatform"
        >
          <template #value="{ value: slug }">
            <span class="name-line">
              <PlatformNameIcon :platform="platformFor(slug)" :size="18" />
              <span>{{ platformOptions.find((entry) => entry.value === slug)?.label || slug }}</span>
            </span>
          </template>
          <template #option="{ option }">
            <span class="name-line">
              <PlatformNameIcon :platform="platformFor(option.value)" :size="18" />
              <span>{{ option.label }}</span>
            </span>
          </template>
        </Select>
        <RouterLink v-if="platformSlug" class="btn ghost" :to="`/platform/${encodeURIComponent(platformSlug)}`">Games and BIOS files</RouterLink>
      </div>

      <div v-if="emulatorUpdates.length" class="card">
        <div class="card-head">
          <div class="grow">
            <h3 class="name-line"><PlatformNameIcon :platform="selectedPlatform" :size="20" /><span>Updates for {{ platformName }}</span></h3>
            <p class="sub">Newer releases from the emulators' own channels.</p>
          </div>
          <span class="chip warn">{{ emulatorUpdates.length }} available</span>
        </div>
        <div v-for="row in emulatorUpdates" :key="row.emulator" class="update-row">
          <div class="grow">
            <div class="t name-line"><EmulatorNameIcon :id="row.emulator" :name="row.name" :size="18" /><span>{{ row.name || row.emulator }}</span></div>
            <div class="s">{{ row.kind === 'appimage' ? 'AppImage' : row.kind }} · {{ row.current_version && row.latest_version ? `${row.current_version} → ${row.latest_version}` : row.latest_version ? `installed build → ${row.latest_version}` : 'a newer release is published' }}</div>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div class="grow">
            <h3 class="name-line"><PlatformNameIcon :platform="selectedPlatform" :size="20" /><span>Emulators for {{ platformName }}</span></h3>
            <p class="sub">{{ installed.length }} installed of {{ emulators.length }} known for this platform.</p>
          </div>
          <button class="btn small ghost" type="button" @click="emulatorsQuery.refetch()"><AppIcon name="refresh" /> Refresh</button>
        </div>
        <p v-if="emulatorsQuery.isError.value" class="note">Emulator inventory unavailable.</p>
        <div v-else-if="!emulators.length" class="note">No emulator is registered for this platform.</div>
        <div v-else class="emu-rows">
          <div v-for="row in emulators" :key="row.id" class="emu-row">
            <div class="grow">
              <div class="emu-name name-line"><EmulatorNameIcon :id="row.id" :name="row.name" :size="20" /><span>{{ row.name }}</span></div>
              <div class="note">
                {{ row.installed ? 'Installed' : 'Not installed' }}
                <template v-if="row.installs?.[0]?.kind"> · {{ kindName(row.installs[0].kind) }}<template v-if="row.installs[0].scope"> ({{ row.installs[0].scope }})</template></template>
                <template v-if="row.installs?.[0]?.version"> · {{ row.installs[0].version }}</template>
              </div>
              <div v-if="jobs[row.id] && !['succeeded', 'failed', 'canceled'].includes(jobs[row.id]!.state)" class="update-progress">
                <i :style="{ width: `${Math.max(4, Number(jobs[row.id]!.progress || 0))}%` }" />
              </div>
              <Banner v-if="jobs[row.id]?.state === 'failed'" tone="bad" compact :text="jobError(jobs[row.id], 'The install failed.')" />
            </div>
            <div class="row">
              <span v-if="row.installed && row.id === inUse" class="chip ok" data-test="in-use">In use</span>
              <button v-else-if="row.installed" class="btn small" type="button" :disabled="Boolean(busy)" @click="choose(row)">Use for {{ platformName }}</button>
              <button v-if="uninstallable(row)" class="btn small danger" type="button" :disabled="Boolean(busy)" @click="uninstall(row)">Uninstall</button>
              <span v-else-if="!row.installed && !installable(row, android)" class="note" data-test="no-install">{{ notInstallableLine(android, row) }}</span>
              <template v-else-if="!row.installed">
                <button v-if="installSource(row, android) || !apkMethod(row)" class="btn small primary" type="button" :disabled="Boolean(busy)" @click="install(row)"><AppIcon name="download" /> {{ installLabel(row, android) }}</button>
                <button v-if="apkMethod(row)" class="btn small" type="button" data-test="install-apk" :disabled="Boolean(busy)" @click="install(row, true)"><AppIcon name="download" /> Install</button>
              </template>
            </div>
          </div>
        </div>
      </div>

      <div v-if="cores && emulators.some((row) => row.id === 'retroarch')" class="card">
        <div class="card-head">
          <div class="grow">
            <h3>RetroArch cores</h3>
            <p class="sub">
              <template v-if="cores.preferred?.length">Preferred for {{ platformName }}: {{ cores.platform_core || 'not chosen' }}.</template>
              <template v-else>No RetroArch core is registered for {{ platformName }}.</template>
            </p>
          </div>
        </div>
        <div v-if="cores.missing?.length" class="core-list">
          <div v-for="core in cores.missing" :key="core" class="core-row">
            <span>{{ core }}</span>
            <button class="btn small" type="button" :disabled="Boolean(busy)" @click="installCore(core)"><AppIcon name="download" /> Install</button>
          </div>
        </div>
        <div v-if="platformCores.length" class="core-list">
          <div v-for="core in platformCores" :key="core.name" class="core-row">
            <span>{{ core.name }}<span v-if="(cores.preferred || []).includes(core.name)" class="chip" style="margin-left:8px">preferred</span></span>
            <button class="btn small ghost" type="button" :disabled="Boolean(busy)" @click="removeCore(core.name)">Remove</button>
          </div>
        </div>
      </div>

      <div v-if="bios" class="card">
        <div class="card-head">
          <div class="grow">
            <h3 class="name-line"><PlatformNameIcon :platform="selectedPlatform" :size="20" /><span>BIOS for {{ platformName }}</span></h3>
            <p class="sub">{{ biosReady ? 'Every required file is here.' : 'Some required files are missing. Get them under Games and BIOS files.' }}</p>
          </div>
          <span class="chip" :class="biosReady ? 'ok' : 'warn'">{{ biosReady ? 'Ready' : 'Missing files' }}</span>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div class="grow">
            <h3>Saves on this machine</h3>
            <p class="sub">What the emulator writes for {{ platformName }}.</p>
          </div>
        </div>
        <p v-if="!saveRows.length" class="note">No saves for this platform on this machine yet.</p>
        <div v-else class="file-list">
          <div v-for="(row, index) in shownSaves" :key="index" class="file-row">
            <span class="n" :title="String(row.path || '')">{{ saveArtifactName(row) }}</span>
            <span>{{ saveArtifactEmulator(row) }}</span>
            <span>{{ fmtBytes(saveArtifactSize(row)) }}</span>
            <span :title="String(row.mtime || '')">{{ saveArtifactDate(row) }}</span>
          </div>
        </div>
        <button v-if="saveRows.length > shownSaves.length" class="btn small ghost file-more" type="button" @click="allSaves = true">
          Show all {{ saveRows.length }}
        </button>
      </div>

      <div v-if="configs.length" class="card">
        <div class="card-head">
          <div class="grow">
            <h3>Named configs</h3>
            <p class="sub">EmuLibrary's curated configurations for this platform.</p>
          </div>
        </div>
        <div v-for="config in configs" :key="config.id" class="config-row">
          <div class="t">{{ config.name }}</div>
          <div class="s">{{ config.description }}</div>
        </div>
      </div>

      <h2 class="section-title">Every platform</h2>

      <div v-if="cheevos && android" class="card" data-test="android-achievements">
        <div class="card-head">
          <div class="grow">
            <h3>RetroAchievements</h3>
            <p class="sub">Sign in inside each emulator you play. Android does not let RomMArcade change another app's settings, so it cannot do this for you.</p>
          </div>
        </div>
        <div v-if="accounts.length" class="emu-rows">
          <div v-for="row in accounts" :key="row.emulator" class="emu-row">
            <div class="grow">
              <div class="emu-name name-line"><EmulatorNameIcon :id="row.emulator" :name="row.name" :size="20" /><span>{{ row.name || row.emulator }}</span></div>
              <div class="note">{{ androidSignInStep(row.emulator, row.name) }}</div>
            </div>
          </div>
        </div>
        <p v-else class="note">Install RetroArch, Dolphin, PPSSPP, DuckStation or Flycast to earn achievements on this device.</p>
      </div>

      <div v-else-if="cheevos" class="card">
        <div class="card-head">
          <div class="grow">
            <h3>RetroAchievements</h3>
            <p class="sub">One account, written into each emulator's own settings. EmuLibrary knows which key every emulator reads, and changes only those keys.</p>
          </div>
          <span class="chip" :class="storedAccount.token_set ? 'ok' : ''">
            <AppIcon v-if="storedAccount.token_set" name="check" :size="12" />
            {{ storedAccount.token_set ? `Saved: ${storedAccount.username}` : 'No saved account' }}
          </span>
        </div>

        <Banner
          v-if="storedAccount.legacy"
          tone="warn"
          title="The saved credential is a Web API key, not a login token"
          text="Emulators cannot use it. Enter your RetroAchievements password once to replace it everywhere; the old key is ignored."
        />

        <div class="form-grid">
          <div class="field">
            <label for="cheevosUser">Username</label>
            <InputText id="cheevosUser" v-model="cheevosUser" placeholder="RetroAchievements username" autocomplete="username" spellcheck="false" />
          </div>
          <div class="field">
            <label for="cheevosPassword">Password</label>
            <InputText id="cheevosPassword" v-model="cheevosPassword" type="password" :placeholder="storedAccount.token_set ? '•••••••• token saved, leave blank to reuse' : 'RetroAchievements password'" autocomplete="current-password" />
          </div>
        </div>
        <p class="hint">The password is used once to get a login token. It is not saved.</p>
        <div class="row account-actions">
          <label class="switch"><input v-model="cheevosHardcore" type="checkbox"> <span>Turn hardcore mode on</span></label>
          <button class="btn primary" type="button" :disabled="!enabled || Boolean(busy)" @click="signIn('')"><AppIcon name="check" /> Sign in to all</button>
        </div>

        <div v-if="accounts.length" class="emu-rows" style="margin-top:12px">
          <div v-for="row in accounts" :key="row.emulator" class="emu-row">
            <div class="grow">
              <div class="emu-name name-line"><EmulatorNameIcon :id="row.emulator" :name="row.name" :size="20" /><span>{{ row.name || row.emulator }}</span></div>
              <div class="note">{{ row.signed_in ? row.username : 'Not signed in' }}{{ row.hardcore ? ' · hardcore' : '' }}</div>
            </div>
            <div class="row">
              <button v-if="row.signed_in" class="btn small ghost" type="button" :disabled="Boolean(busy)" @click="signOut(row.emulator)">Sign out</button>
              <button v-else class="btn small" type="button" :disabled="!enabled || Boolean(busy)" @click="signIn(row.emulator)">Sign in</button>
            </div>
          </div>
        </div>
        <p v-else class="note">No installed emulator on this machine supports RetroAchievements through EmuLibrary.</p>
        <p v-if="unsupported.length" class="hint">
          {{ unsupported.length }} installed emulator{{ unsupported.length === 1 ? '' : 's' }}
          ({{ unsupported.map((row) => row.name).join(', ') }}) do not support RetroAchievements.
        </p>
        <div v-if="storedAccount.token_set" class="row" style="margin-top:12px">
          <button class="btn small ghost" type="button" :disabled="Boolean(busy)" @click="signOut('', true)">Forget the saved account</button>
        </div>
      </div>

      <div v-if="layout" class="card">
        <div class="card-head">
          <div class="grow">
            <h3>Folders</h3>
            <p class="sub">Where games, BIOS files, saves and states are kept. The emulators themselves stay where they were installed.</p>
          </div>
        </div>
        <div class="folder-form">
          <div class="field">
            <label for="layoutPreset">Structure</label>
            <Select v-model="layoutPreset" :options="layout.presets || []" option-label="label" option-value="id" input-id="layoutPreset" aria-label="Folder structure" :disabled="!enabled" />
          </div>
          <div class="field">
            <label for="layoutRoot">Main folder</label>
            <InputText id="layoutRoot" v-model="layoutRoot" placeholder="/home/you/EmuLibrary" spellcheck="false" :title="layoutRoot" :disabled="!enabled" />
          </div>
          <button class="btn" type="button" :disabled="!enabled || busy === 'layout'" @click="saveLayout"><AppIcon name="check" /> Save folders</button>
        </div>
        <p v-if="chosenPreset?.description" class="hint">{{ chosenPreset.description }}</p>
        <div class="facts folder-facts">
          <div class="fact wide"><div class="k">ROMs</div><div class="v mono" :title="layout.roms_root">{{ layout.roms_root }}</div></div>
          <div class="fact wide"><div class="k">BIOS</div><div class="v mono" :title="layout.bios_root">{{ layout.bios_root }}</div></div>
          <div class="fact wide"><div class="k">Saves</div><div class="v mono" :title="layout.saves_root">{{ layout.saves_root }}</div></div>
          <div class="fact wide"><div class="k">States</div><div class="v mono" :title="layout.states_root">{{ layout.states_root }}</div></div>
          <div class="fact wide"><div class="k">Tools</div><div class="v mono" :title="layout.tools_root">{{ layout.tools_root }}</div></div>
        </div>
        <p v-if="layout.warnings?.length" class="hint">{{ layout.warnings.join(' · ') }}</p>
        <p class="hint">Resolved preset: {{ layout.preset }} · folder naming: {{ layout.naming }}</p>
      </div>
    </div>
  </template>
</template>

<style scoped>
.emu-status { margin-bottom: 20px; }
.settings-body { gap: 16px; }
.settings-body > .section-title { margin: 14px 0 0; }
.platform-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 10px 12px; }
.platform-bar label { font-family: var(--mono); font-size: 11.5px; letter-spacing: .1em; text-transform: uppercase; color: var(--muted-2); }
.platform-select { flex: 0 1 380px; min-width: 0; }
.folder-form { display: grid; grid-template-columns: minmax(170px, 230px) minmax(0, 1fr) auto; align-items: end; gap: 12px; }
.folder-form + .hint { margin: 8px 0 0; }
.folder-facts { margin: 16px 0 10px; }
.account-actions { justify-content: space-between; margin-top: 12px; }
.emu-rows { display: grid; }
.emu-row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; padding: 10px 0; border-top: 1px solid var(--line-soft); }
.emu-row .grow { flex: 1 1 200px; min-width: 0; }
.emu-row:last-child { padding-bottom: 0; }
.account-actions + .emu-rows { margin-top: 14px; }
.emu-name { font-weight: 650; }
.core-list { display: grid; }
.core-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 7px 0; border-top: 1px solid var(--line-soft); }
.config-row { padding: 8px 0; border-top: 1px solid var(--line-soft); }
.config-row .t { font-weight: 600; }
.config-row .s { color: var(--muted); font-size: 13px; }
@media (max-width: 699px) {
  .folder-form { grid-template-columns: minmax(0, 1fr); }
  .platform-select { flex: 1 1 100%; }
}
</style>
