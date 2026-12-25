<script setup lang="ts">
import { computed, ref } from 'vue'
import type { AchievementGameProgress } from '@/api/types'
import { useAchievementsQuery } from '@/composables/queries'
import { plural, timeAgo } from '@/lib/format'
import AppIcon from '@/components/ui/AppIcon.vue'
import EmptyState from '@/components/ui/EmptyState.vue'
import PageHeader from '@/components/ui/PageHeader.vue'
import PageSkeleton from '@/components/ui/PageSkeleton.vue'
import PlatformNameIcon from '@/components/ui/PlatformNameIcon.vue'

/**
 * The library-wide Achievements page: RetroAchievements as a trophy case.
 * RomM supplies both the sets and the account's earned progress, so every row
 * opens the game's own Achievements tab without another lookup.
 */
type Filter = 'all' | 'progress' | 'completed' | 'unplayed'

const query = useAchievementsQuery()
const filter = ref<Filter>('all')

const overview = computed(() => query.overview.value)
const totals = computed(() => overview.value?.totals ?? null)
const games = computed<AchievementGameProgress[]>(() => overview.value?.games ?? [])
const linked = computed(() => Boolean(overview.value?.linked))
const username = computed(() => overview.value?.ra_username || '')

const sub = computed(() => {
  if (query.isPending.value) return 'Reading achievements from RomM…'
  if (query.isError.value) return ''
  if (!overview.value) return ''
  if (!games.value.length) return 'RetroAchievements sets matched to games in this library.'
  const scope = `${plural(totals.value!.games, 'game')} with achievement sets`
  return linked.value
    ? `RetroAchievements synced as ${username.value} · ${scope}`
    : `Waiting for RomM to link a RetroAchievements account · ${scope}`
})

const counts = computed(() => ({
  all: games.value.length,
  progress: games.value.filter((game) => game.earned > 0 && !game.completed).length,
  completed: games.value.filter((game) => game.completed).length,
  unplayed: games.value.filter((game) => game.earned === 0).length,
}))

const filters = computed<Array<{ id: Filter; label: string; count: number }>>(() => [
  { id: 'all', label: 'All', count: counts.value.all },
  { id: 'progress', label: 'In progress', count: counts.value.progress },
  { id: 'completed', label: 'Completed', count: counts.value.completed },
  { id: 'unplayed', label: 'Not started', count: counts.value.unplayed },
])

const visible = computed(() => games.value.filter((game) => {
  if (filter.value === 'progress') return game.earned > 0 && !game.completed
  if (filter.value === 'completed') return game.completed
  if (filter.value === 'unplayed') return game.earned === 0
  return true
}))

const errorText = computed(() => (query.error.value instanceof Error
  ? query.error.value.message
  : 'RomM did not return achievement progress.'))

function barWidth(percent: number, earned: number): string {
  return `${earned > 0 ? Math.max(2, Math.min(100, percent)) : 0}%`
}

function awardNote(game: AchievementGameProgress): string {
  if (!game.last_awarded) return ''
  const ago = timeAgo(game.last_awarded)
  return ago ? `Last award ${ago}` : ''
}

function retry(): void {
  void query.refetch()
}
</script>

<template>
  <PageHeader eyebrow="Achievements" title="Trophy case" :sub="sub">
    <template #actions>
      <span v-if="linked" class="chip ach-user" title="RetroAchievements account synced through RomM">
        <AppIcon name="trophy" :size="12" /> {{ username }}
      </span>
      <button class="btn small" type="button" :disabled="query.isFetching.value" @click="retry">
        <AppIcon name="refresh" :size="14" /> Refresh
      </button>
    </template>
  </PageHeader>

  <PageSkeleton v-if="query.isPending.value" :rows="5" :cards="0" />

  <EmptyState
    v-else-if="query.isError.value && !overview"
    glyph="alert"
    tone="bad"
    title="Achievements didn't load"
    :body="errorText"
    detail="GET /api/achievements"
  >
    <div class="row">
      <button class="btn" type="button" @click="retry"><AppIcon name="refresh" /> Retry</button>
      <RouterLink class="btn ghost" to="/settings/server"><AppIcon name="server" /> Server settings</RouterLink>
    </div>
  </EmptyState>

  <template v-else-if="overview && games.length">
    <div v-if="!linked" class="bios-banner">
      <AppIcon class="icon" name="trophy" :size="20" />
      <div class="txt">
        <b>RetroAchievements is not linked to RomM.</b>
        Link your account in RomM to sync earned achievements. The sets below still show every
        achievement a game offers.
      </div>
    </div>

    <div v-if="totals" class="ach-summary" role="group" aria-label="Achievement totals">
      <div class="ach-stats">
        <div class="ach-score with-bar" :title="`${totals.earned} of ${totals.total} achievements earned`">
          <div class="ach-total">{{ totals.earned.toLocaleString() }} / {{ totals.total.toLocaleString() }}</div>
          <div class="ach-label">achievements · {{ totals.percent }}%</div>
          <div class="ach-bar" :title="`${totals.earned} of ${totals.total} achievements earned`">
            <i :style="{ width: barWidth(totals.percent, totals.earned) }" />
          </div>
        </div>
        <div class="ach-score" :title="`${totals.points_earned.toLocaleString()} of ${totals.points.toLocaleString()} points`">
          <div class="ach-total">{{ totals.points_earned.toLocaleString() }} / {{ totals.points.toLocaleString() }}</div>
          <div class="ach-label">points · {{ totals.points_percent }}%</div>
        </div>
        <div class="ach-score" :title="`${totals.played} of ${totals.games} games with progress`">
          <div class="ach-total">{{ totals.played }} / {{ totals.games }}</div>
          <div class="ach-label">games started</div>
        </div>
        <div class="ach-score" title="Games with every achievement earned">
          <div class="ach-total">{{ totals.completed }}</div>
          <div class="ach-label">completed</div>
        </div>
        <div class="ach-score" title="Achievements earned in RetroAchievements hardcore mode">
          <div class="ach-total">{{ totals.hardcore.toLocaleString() }}</div>
          <div class="ach-label">hardcore</div>
        </div>
      </div>
    </div>

    <div class="ach-filters" role="group" aria-label="Filter achievement games">
      <button
        v-for="entry in filters"
        :key="entry.id"
        class="ach-filter"
        :class="{ active: filter === entry.id }"
        type="button"
        :aria-pressed="filter === entry.id"
        @click="filter = entry.id"
      >
        {{ entry.label }} · {{ entry.count }}
      </button>
    </div>

    <div v-if="visible.length" class="ach-games">
      <RouterLink
        v-for="game in visible"
        :key="game.id"
        class="ach-game"
        :class="{ completed: game.completed }"
        :to="`/game/${game.id}/achievements`"
        :title="`Open ${game.name} achievements`"
      >
        <span class="ach-game-cover" aria-hidden="true">
          <img
            v-if="game.cover"
            :src="`/api/cover/${game.id}?size=small`"
            alt=""
            loading="lazy"
            decoding="async"
          >
          <AppIcon v-else name="trophy" :size="16" />
        </span>
        <span class="ach-game-main">
          <span class="ach-game-title">
            <span class="ach-game-name">{{ game.name }}</span>
            <span v-if="game.completed" class="ach-complete"><AppIcon name="check" :size="11" /> Completed</span>
          </span>
          <span class="ach-game-meta">
            <span class="name-line">
              <PlatformNameIcon :slug="game.platform_fs_slug" :size="14" />
              <span>{{ game.platform_name || 'Unknown platform' }}</span>
            </span>
            · {{ game.earned }} / {{ game.total }} achievements
            <template v-if="game.last_awarded"> · {{ awardNote(game) }}</template>
          </span>
          <span class="ach-game-bar" aria-hidden="true">
            <i :style="{ width: barWidth(game.percent, game.earned) }" />
          </span>
        </span>
        <span class="ach-game-facts">
          <span class="ach-game-pct">{{ game.percent }}%</span>
          <span class="ach-game-points">{{ game.points_earned }} / {{ game.points }} pts</span>
          <span v-if="game.hardcore" class="ach-hardcore">{{ game.hardcore }} hardcore</span>
        </span>
      </RouterLink>
    </div>

    <EmptyState
      v-else
      glyph="trophy"
      :title="`No games match ${filters.find((entry) => entry.id === filter)?.label.toLowerCase() || 'this filter'}`"
      body="The other filters still have games with achievement sets."
    >
      <button class="btn small" type="button" @click="filter = 'all'">Show all games</button>
    </EmptyState>
  </template>

  <EmptyState
    v-else-if="overview"
    glyph="trophy"
    title="No achievements in this library yet"
    body="RomM has not matched any game to RetroAchievements. Match games in RomM and rescan, then refresh this page."
  >
    <div class="row">
      <button class="btn primary" type="button" @click="retry"><AppIcon name="refresh" /> Refresh</button>
      <RouterLink class="btn ghost" to="/library"><AppIcon name="cart" /> Browse the Library</RouterLink>
    </div>
  </EmptyState>
</template>

<style scoped>
.ach-user { display: inline-flex; align-items: center; gap: 6px; }
.bios-banner { margin-bottom: 18px; }
.ach-summary { margin-bottom: 20px; }
.ach-filters { margin-bottom: 14px; }
.ach-games { display: grid; gap: 8px; }
.ach-game {
  display: grid; grid-template-columns: 44px minmax(0, 1fr) auto; align-items: center; gap: 14px;
  padding: 12px 14px; border: 1px solid var(--line-soft); border-radius: 10px;
  background: color-mix(in srgb, var(--bg) 30%, transparent); text-decoration: none; color: inherit;
  transition: border-color .15s, background .15s;
}
.ach-game:hover, .ach-game:focus-visible {
  border-color: color-mix(in srgb, var(--cyan) 35%, transparent); background: color-mix(in srgb, var(--cyan) 5%, transparent);
}
.ach-game.completed { border-color: color-mix(in srgb, var(--green) 22%, transparent); background: color-mix(in srgb, var(--green) 4%, transparent); }
.ach-game-cover {
  width: 44px; height: 58px; display: grid; place-items: center; overflow: hidden;
  border: 1px solid var(--line-soft); border-radius: 6px; background: var(--panel-2); color: var(--muted-2);
}
.ach-game-cover img { width: 100%; height: 100%; object-fit: cover; display: block; }
.ach-game-main { min-width: 0; display: grid; gap: 5px; }
.ach-game-title { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; min-width: 0; }
.ach-game-name {
  font-weight: 650; font-size: 14.5px; color: var(--text);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%;
}
.ach-complete {
  display: inline-flex; align-items: center; gap: 4px; height: 21px; padding: 0 7px; border-radius: 6px;
  border: 1px solid color-mix(in srgb, var(--green) 30%, transparent); background: color-mix(in srgb, var(--green) 10%, transparent);
  color: var(--green); font-family: var(--mono); font-size: 10.5px; letter-spacing: .04em;
}
.ach-complete :deep(.icon) { width: 11px; height: 11px; }
.ach-game-meta { font-size: 12.5px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ach-game-bar { display: block; height: 4px; border-radius: 6px; background: color-mix(in srgb, var(--text) 10%, transparent); overflow: hidden; }
.ach-game-bar i { display: block; height: 100%; border-radius: inherit; background: var(--cyan); }
.ach-game.completed .ach-game-bar i { background: var(--green); }
.ach-game-facts { display: grid; justify-items: end; gap: 2px; min-width: 86px; }
.ach-game-pct { font-family: var(--mono); font-size: 17px; color: var(--text); line-height: 1.1; }
.ach-game.completed .ach-game-pct { color: var(--green); }
.ach-game-points, .ach-hardcore { font-family: var(--mono); font-size: 11px; color: var(--muted); letter-spacing: .02em; }
.ach-hardcore { color: var(--amber); }
@media (max-width: 620px) {
  .ach-game { grid-template-columns: 40px minmax(0, 1fr); }
  .ach-game-cover { width: 40px; height: 54px; }
  .ach-game-facts { grid-column: 2; justify-items: start; grid-auto-flow: column; gap: 8px; align-items: baseline; }
  .ach-game-meta { white-space: normal; }
}
</style>
