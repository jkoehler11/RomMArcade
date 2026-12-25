<script setup lang="ts">
import { computed } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { RomDetail } from '@/api/types'
import { useRomPlaytimeQuery } from '@/composables/queries'
import { timeAgo } from '@/lib/format'
import AppIcon from '../ui/AppIcon.vue'

/**
 * The line under the title: how good the game is, how far you are, and when
 * you last played.  Each part shows only once it is known; the achievements
 * and play time are the same queries their own tab and card read.
 *
 * `notPlayed` is for a readout that names a never-played game instead of
 * showing nothing (Big Picture's hero, #267): it appears only once the play
 * time read has answered, never as a placeholder while it is in flight.
 */
const props = withDefaults(defineProps<{ rom: RomDetail; notPlayed?: boolean }>(), { notPlayed: false })

/** RomM averages every provider's score on a scale of 100. */
const score = computed(() => Math.round(Number(props.rom.average_rating) || 0))

const achievementsQuery = useQuery({
  queryKey: computed(() => keys.romAchievements(props.rom.id)),
  queryFn: () => api.romAchievements(props.rom.id),
  enabled: computed(() => Boolean(props.rom.achievement_count)),
  staleTime: 60_000,
})
/** Without a RetroAchievements account in RomM, 0 of 40 would be a claim. */
const achievements = computed(() => {
  const data = achievementsQuery.data.value
  if (!data?.linked || !data.count) return null
  return { earned: data.earned, count: data.count, percent: Math.round((data.earned / data.count) * 100) }
})

const { playtime, isSuccess: playtimeAnswered } = useRomPlaytimeQuery(() => props.rom.id)
const lastPlayed = computed(() => {
  const seconds = Number(playtime.value?.last_played) || 0
  return seconds > 0 ? timeAgo(new Date(seconds * 1000).toISOString()) : ''
})
const notPlayedYet = computed(() => props.notPlayed
  && playtimeAnswered.value
  && !score.value
  && !achievements.value
  && !lastPlayed.value)
</script>

<template>
  <div v-if="score || achievements || lastPlayed || notPlayedYet" class="hero-stats">
    <span v-if="score" class="hero-stat score" title="Average review score in RomM, out of 100">
      <AppIcon name="star" :size="16" /> <b>{{ score }}</b><span class="of">/ 100</span>
    </span>
    <span v-if="achievements" class="hero-stat" :title="`${achievements.percent}% of the achievements`">
      <AppIcon name="trophy" :size="15" /> <b>{{ achievements.earned }}</b><span class="of">/ {{ achievements.count }} achievements</span>
      <span class="hero-stat-bar" aria-hidden="true"><i :style="{ width: `${achievements.percent}%` }" /></span>
    </span>
    <span v-if="lastPlayed" class="hero-stat">
      <AppIcon name="clock" :size="15" /> Last played {{ lastPlayed }}
    </span>
    <span v-else-if="notPlayedYet" class="hero-stat not-played">Not played yet</span>
  </div>
</template>

<style scoped>
.hero-stats { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 20px; margin: 2px 0 14px; color: var(--muted); font-size: 14px; }
.hero-stat { display: inline-flex; align-items: center; gap: 6px; white-space: nowrap; }
.hero-stat b { color: var(--text); font-weight: 750; }
.hero-stat .of { color: var(--muted); }
.hero-stat.score .icon { color: var(--amber); }
.hero-stat-bar { width: 84px; height: 5px; margin-left: 4px; border-radius: 8px; background: color-mix(in srgb, var(--text) 16%, transparent); overflow: hidden; }
.hero-stat-bar i { display: block; height: 100%; border-radius: inherit; background: var(--cyan); }
@media (max-width: 699px) { .hero-stats { gap: 4px 12px; margin: 6px 0 0; font-size: 12.5px; } .hero-stat-bar { width: 48px; } }
</style>
