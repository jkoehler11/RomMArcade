<script setup lang="ts">
/**
 * The game page's play-time card, shaped like RecompLauncher's: a two-week bar
 * chart beside the totals this computer kept.  The backend records a session
 * when the emulator closes, so the query refreshes on a timer while the page
 * stays open and again when the window comes back from the game.
 */
import { computed } from 'vue'
import { useRomPlaytimeQuery } from '@/composables/queries'
import { fmtPlaytimeWords } from '@/lib/format'
import { playBarPercent, playDays } from '@/lib/playtime'

const props = defineProps<{ romId: number }>()

const query = useRomPlaytimeQuery(() => props.romId)
const stats = computed(() => query.playtime.value)
const visible = computed(() => Boolean(stats.value && stats.value.sessions > 0))
const days = computed(() => playDays(stats.value?.recent || []))
const maxSeconds = computed(() => Math.max(60, ...days.value.map((day) => day.secs)))
const bars = computed(() => days.value.map((day) => ({
  ...day,
  percent: playBarPercent(day.secs, maxSeconds.value),
  tip: `${day.label}: ${day.secs ? fmtPlaytimeWords(day.secs) : 'not played'}`,
})))
const playedLabel = computed(() => {
  const current = stats.value
  if (!current || !current.last_played) return 'Not played yet'
  return current.played_secs < 60 ? 'Under a minute' : fmtPlaytimeWords(current.played_secs)
})
const rows = computed<Array<[string, string]>>(() => {
  const current = stats.value
  if (!current) return []
  return [
    ['Played', playedLabel.value],
    ['This Week', fmtPlaytimeWords(current.week_secs)],
    ['This Month', fmtPlaytimeWords(current.month_secs)],
    ['Sessions', String(current.sessions)],
    ['Longest', fmtPlaytimeWords(current.longest)],
  ]
})
</script>

<template>
  <section v-if="visible" class="play-time-card" aria-labelledby="play-time-title">
    <div class="play-time-head">
      <h2 id="play-time-title">Your Play Time</h2>
      <span>The Last Two Weeks</span>
    </div>
    <div class="play-time-body">
      <div
        v-if="bars.some((bar) => bar.secs > 0)"
        class="play-time-bars"
        role="img"
        aria-label="Play time over the last two weeks"
      >
        <div v-for="bar in bars" :key="bar.date.getTime()" class="play-bar" :title="bar.tip">
          <span class="play-bar-track">
            <i :class="{ zero: !bar.secs }" :style="{ height: `${bar.percent}%` }" />
          </span>
          <span class="play-bar-day">{{ bar.letter }}</span>
        </div>
      </div>
      <p v-else class="play-time-none">Not played in the last two weeks.</p>
      <dl class="play-time-stats">
        <div v-for="[label, value] in rows" :key="label">
          <dt>{{ label }}</dt>
          <dd>{{ value }}</dd>
        </div>
      </dl>
    </div>
  </section>
</template>

<style scoped>
.play-time-card {
  margin: 0 0 24px; padding: 18px 20px; border: 1px solid var(--line);
  border-radius: 12px; background: var(--panel);
}
.play-time-head {
  display: flex; align-items: baseline; justify-content: space-between;
  gap: 12px; margin-bottom: 14px;
}
.play-time-head h2 { margin: 0; font-size: 16px; letter-spacing: -.01em; }
.play-time-head span { color: var(--muted); font-size: 12.5px; white-space: nowrap; }
.play-time-body {
  display: grid; grid-template-columns: minmax(0, 1fr) minmax(220px, 280px);
  gap: 24px; align-items: end;
}
.play-time-bars {
  display: grid; grid-template-columns: repeat(14, minmax(0, 1fr));
  gap: 6px; align-items: end;
}
.play-bar { display: grid; grid-template-rows: 100px auto; gap: 6px; justify-items: center; min-width: 0; }
.play-bar-track { width: 100%; height: 100px; display: flex; align-items: flex-end; }
.play-bar-track i {
  display: block; width: 100%; min-height: 6px; border-radius: 5px 5px 2px 2px;
  background: linear-gradient(180deg, var(--cyan), color-mix(in srgb, var(--cyan) 35%, transparent));
}
.play-bar-track i.zero { height: 2px !important; min-height: 2px; background: var(--line-strong); opacity: .55; }
.play-bar-day {
  font-family: var(--mono); font-size: 10.5px; color: var(--muted-2); text-transform: uppercase;
}
.play-time-stats {
  margin: 0; padding: 0 0 0 20px; border-left: 1px solid var(--line);
  display: grid;
}
.play-time-stats > div {
  display: flex; align-items: center; justify-content: space-between; gap: 12px;
  padding: 7px 0; border-top: 1px solid var(--line-soft);
}
.play-time-stats > div:first-child { border-top: 0; }
.play-time-stats dt {
  font-family: var(--mono); font-size: 11px; letter-spacing: .08em;
  text-transform: uppercase; color: var(--muted);
}
.play-time-stats dd { margin: 0; font-size: 14px; font-weight: 650; white-space: nowrap; }
.play-time-none { margin: 0; align-self: center; color: var(--muted); font-size: 14px; }
@media (max-width: 900px) {
  .play-time-body { grid-template-columns: 1fr; }
  .play-time-stats { border-left: 0; padding-left: 0; }
}
</style>
