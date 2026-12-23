<script setup lang="ts">
import { computed, ref } from 'vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import { machineId, machineLabel } from '@/api/machine'
import type { Achievement, Cheevos, CheevosAccountRow, RomDetail } from '@/api/types'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { androidSignInStep } from '@/lib/achievementsSignIn'
import { shortDate } from '@/lib/format'
import { isAndroidShell } from '@/lib/tauri'
import AppIcon from '../ui/AppIcon.vue'
import EmptyState from '../ui/EmptyState.vue'

const props = defineProps<{ rom: RomDetail }>()
const status = useStatusStore()
const queryClient = useQueryClient()
const toasts = useToasts()
const typeFilter = ref('all')
const statusFilter = ref<'all' | 'earned' | 'locked'>('all')
const turningOn = ref(false)
/** The Emulators page should open on this game's platform, not a default one. */
const emulatorsRoute = computed(() => {
  const slug = String(props.rom.mapping?.platform || props.rom.platform_fs_slug || props.rom.platform_slug || '')
  return { path: '/emulators', query: slug ? { platform: slug } : {} }
})

const achievementsQuery = useQuery({
  queryKey: computed(() => keys.romAchievements(props.rom.id)),
  queryFn: () => api.romAchievements(props.rom.id),
  staleTime: 60_000,
})
const cheevosQuery = useQuery({
  queryKey: keys.cheevos,
  queryFn: () => api.cheevos(),
  enabled: computed(() => status.emulationReady.value),
  staleTime: 60_000,
})

const data = computed(() => achievementsQuery.data.value)
const rows = computed<Achievement[]>(() => data.value?.achievements || [])
const TYPES = [
  { id: 'all', label: 'All' },
  { id: 'progression', label: 'Progression' },
  { id: 'missable', label: 'Missable' },
  { id: 'win_condition', label: 'Win Condition' },
]
const TYPE_LABEL: Record<string, string> = { progression: 'Progression', missable: 'Missable', win_condition: 'Win Condition' }

const visible = computed(() => rows.value.filter((item) => {
  if (typeFilter.value !== 'all' && item.type !== typeFilter.value) return false
  if (statusFilter.value === 'earned' && !item.earned) return false
  if (statusFilter.value === 'locked' && item.earned) return false
  return true
}))

const launcher = computed(() => {
  const mapping = props.rom.mapping || {}
  if (mapping.launcher) return { id: String(mapping.launcher), name: mapping.launcher_name || mapping.launcher }
  return null
})

const gate = computed(() => {
  if (!status.emulationReady.value || !launcher.value) return null
  const cheevos: Cheevos | undefined = cheevosQuery.data.value
  if (!cheevos || cheevos.error) return null
  const account = cheevos.account || {}
  const rows = cheevos.accounts || []
  const row = rows.find((item) => item.emulator === launcher.value!.id)
  const name = row?.name || launcher.value!.name
  if (!row) {
    const unsupported = (cheevos.unsupported || []).find((item) => item.emulator === launcher.value!.id)
    if (!unsupported) return null
    return {
      kind: 'unsupported' as const,
      tone: 'warn',
      icon: 'trophy' as const,
      title: `${name} cannot report RetroAchievements.`,
      text: unsupported.reason || 'EmuLibrary signs in only the emulators whose settings it can verify, so this game\'s progress will not be tracked.',
      action: '',
    }
  }
  const platform = String(props.rom.mapping?.platform || props.rom.platform_fs_slug || props.rom.platform_slug || '')
  const core = String(props.rom.mapping?.core || '')
  const support = row.platforms?.[platform]
  const coreSensitive = Boolean(support?.cores?.length)
  const coreMismatch = Boolean(coreSensitive && core && !support!.cores!.includes(core))
  if (support && (!support.supported || coreMismatch)) {
    const cores = support.cores || []
    return {
      kind: 'core' as const,
      tone: 'warn',
      icon: 'alert' as const,
      title: `${name} cannot track achievements for ${props.rom.platform_name || 'this platform'}.`,
      text: coreMismatch
        ? `RetroArch's ${core} core is not a RetroAchievements-supported core for ${props.rom.platform_name || 'this platform'}.${cores.length ? ` Cores that report achievements: ${cores.join(', ')}.` : ''}`
        : (support.reason || 'This emulator has no RetroAchievements support for this platform.'),
      action: '',
    }
  }
  if (isAndroidShell() && !machineId.value) {
    // Android hides the emulator's settings, so whether it is signed in is unknown.
    return {
      kind: 'inside' as const,
      tone: 'warn',
      icon: 'trophy' as const,
      title: `Sign in to RetroAchievements inside ${name}`,
      text: `${androidSignInStep(row.emulator, row.name)} Progress counts once ${name} is signed in; RomMArcade cannot check that on Android.`,
      action: '',
    }
  }
  if (row.signed_in && !account.legacy) {
    return {
      kind: 'ok' as const,
      tone: 'ok',
      icon: 'check' as const,
      title: `Signed in as ${row.username}`,
      text: `RetroAchievements is on in ${name}${coreSensitive && core ? `'s ${core} core` : ''}${row.hardcore ? ', in hardcore mode' : ''}. Progress from ${machineLabel.value} counts.`,
      action: '',
    }
  }
  if (row.username && row.token_set && account.token_set) {
    return {
      kind: 'off' as const,
      tone: 'warn',
      icon: 'alert' as const,
      title: `Achievements are off in ${name}`,
      text: `The account is saved as ${row.username}, but ${name} is not reporting progress.`,
      action: 'turn-on',
    }
  }
  if (row.username && row.token_set) {
    return {
      kind: 'off-unsaved' as const,
      tone: 'warn',
      icon: 'alert' as const,
      title: `Achievements are off in ${name}`,
      text: `${name} has an account saved as ${row.username}, but it is not reporting progress. Sign in again to turn it on.`,
      action: 'sign-in',
    }
  }
  return {
    kind: 'missing' as const,
    tone: 'warn',
    icon: 'alert' as const,
    title: `RetroAchievements is not signed in on ${machineLabel.value}`,
    text: `${name} reports no achievements until it is signed in. The list below comes from RomM; a session played now earns nothing.`,
    action: 'sign-in',
  }
})

const percent = computed(() => (data.value?.count ? Math.round((data.value.earned / data.value.count) * 100) : 0))
const pointsPercent = computed(() => (data.value?.points ? Math.round((data.value.points_earned / data.value.points) * 100) : 0))

function toggleStatus(value: 'earned' | 'locked'): void {
  statusFilter.value = statusFilter.value === value ? 'all' : value
}

async function turnOn(): Promise<void> {
  if (!launcher.value) return
  turningOn.value = true
  try {
    await api.cheevosLogin({ emulator: launcher.value.id })
    toasts.toast(`RetroAchievements turned on in ${launcher.value.name}`, 'good')
    await queryClient.invalidateQueries({ queryKey: keys.cheevos })
  } catch (error) {
    toasts.toast(error instanceof Error ? error.message : String(error), 'bad', 7000)
  } finally {
    turningOn.value = false
  }
}

function rowState(item: Achievement): string {
  const earned = Boolean(item.earned)
  if (!earned) return 'Locked'
  return item.earned_hardcore ? `Hardcore ${shortDate(item.earned_hardcore)}` : `Earned ${shortDate(item.earned)}`
}
</script>

<template>
  <div class="achievements-pane">
    <div v-if="gate" class="ach-gate" :class="gate.tone">
      <AppIcon :name="gate.icon" />
      <div class="txt">
        <b>{{ gate.title }}</b>
        <div>{{ gate.text }}</div>
      </div>
      <button v-if="gate.action === 'turn-on'" class="btn small primary" type="button" :disabled="turningOn" @click="turnOn">
        <span v-if="turningOn" class="spinner" />
        <AppIcon v-else name="check" />
        {{ turningOn ? 'Turning on…' : 'Turn it on' }}
      </button>
      <RouterLink v-if="gate.action === 'sign-in'" class="btn small" :to="emulatorsRoute">Open Emulators</RouterLink>
    </div>

    <p v-if="achievementsQuery.isPending.value" class="note">Reading achievements from RomM…</p>

    <EmptyState
      v-else-if="data && !data.count"
      glyph="trophy"
      title="No achievements for this game"
      body="RomM lists RetroAchievements for games it has matched. This one has none: either the game is not on RetroAchievements, or RomM has not matched its file yet."
    />

    <template v-else-if="data">
      <div class="ach-summary">
        <div class="ach-stats">
          <div class="ach-score with-bar" :title="`${percent}% of the achievements, ${data.earned} of ${data.count}`">
            <div class="ach-total">{{ data.earned }} / {{ data.count }}</div>
            <div class="ach-label">achievements · {{ percent }}%</div>
            <div class="ach-bar" :title="`${data.earned} of ${data.count} achievements earned`">
              <i :style="{ width: `${Math.max(percent, 2)}%` }" />
            </div>
          </div>
          <div class="ach-score" :title="`${pointsPercent}% of the points; ${data.locked || 0} achievements still locked`">
            <div class="ach-total">{{ data.points_earned.toLocaleString() }} / {{ data.points.toLocaleString() }}</div>
            <div class="ach-label">points · {{ pointsPercent }}%</div>
          </div>
          <div class="ach-score" title="Achievements earned in RetroAchievements hardcore mode">
            <div class="ach-total">{{ data.hardcore.toLocaleString() }}</div>
            <div class="ach-label">hardcore</div>
          </div>
          <div v-if="data.types.progression" class="ach-score" title="These count as progression in RetroAchievements. Do them first.">
            <div class="ach-total">{{ data.types.progression }}</div>
            <div class="ach-label">progression</div>
          </div>
          <div v-if="data.types.missable" class="ach-score" title="Missable. Skip one and it's gone for good, so do these before you finish.">
            <div class="ach-total warn">{{ data.types.missable }}</div>
            <div class="ach-label">missable</div>
          </div>
        </div>
      </div>

      <div v-if="!data.linked" class="bios-banner">
        <AppIcon name="info" />
        <div class="txt">
          {{ data.ra_username
            ? `Syncing with RetroAchievements as ${data.ra_username}.`
            : 'RetroAchievements is not linked to this RomM account, so nothing is marked earned. Link it in RomM to see your progress here.' }}
        </div>
      </div>

      <div class="ach-filters" role="tablist">
        <button
          v-for="entry in TYPES"
          :key="entry.id"
          class="ach-filter"
          :class="{ active: typeFilter === entry.id }"
          type="button"
          :title="entry.id === 'all' ? 'Every achievement' : `${data.types[entry.id] || 0} of ${data.count}`"
          @click="typeFilter = entry.id"
        >
          {{ entry.label }}
        </button>
        <span class="ach-filter-sep" />
        <button class="ach-filter status earned" :class="{ active: statusFilter === 'earned' }" type="button" @click="toggleStatus('earned')">
          <span class="glyph">✓</span> Earned
        </button>
        <button class="ach-filter status locked" :class="{ active: statusFilter === 'locked' }" type="button" @click="toggleStatus('locked')">
          <span class="glyph">⊘</span> Locked
        </button>
      </div>

      <div v-if="visible.length" class="ach-list">
        <div v-for="item in visible" :key="item.ra_id" class="ach-row" :class="item.earned ? 'earned' : 'locked'">
          <img v-if="item.earned ? item.badge : (item.badge_lock || item.badge)" class="ach-badge" :src="item.earned ? item.badge : (item.badge_lock || item.badge)" alt="" loading="lazy">
          <div v-else class="ach-badge empty"><AppIcon name="trophy" :size="20" /></div>
          <div class="ach-main">
            <div class="ach-title">
              <span>{{ item.title || 'Untitled achievement' }}</span>
              <span v-if="item.type" class="chip type" :class="item.type">{{ TYPE_LABEL[item.type] || item.type }}</span>
            </div>
            <p v-if="item.description" class="ach-desc">{{ item.description }}</p>
            <div v-if="item.rarity" class="ach-meta">{{ item.rarity.toLocaleString() }} players earned it</div>
          </div>
          <div class="ach-points">
            <span class="n">{{ item.points.toLocaleString() }}</span>
            <span class="u">{{ item.points === 1 ? 'point' : 'points' }}</span>
            <span class="ach-state" :class="item.earned ? 'earned' : 'locked'">
              <AppIcon v-if="item.earned" name="check" :size="11" />
              {{ rowState(item) }}
            </span>
          </div>
        </div>
      </div>
      <p v-else class="note">No achievement matches these filters.</p>
    </template>
  </div>
</template>