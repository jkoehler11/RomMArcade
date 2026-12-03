<script setup lang="ts">
import { computed } from 'vue'
import type { RomDetail } from '@/api/types'
import AppIcon from '../ui/AppIcon.vue'

const props = defineProps<{ rom: RomDetail }>()

function shortDuration(seconds: number): string {
  if (seconds <= 0) return ''
  if (seconds < 3600) return `${Math.max(1, Math.round(seconds / 60))}m`
  const hours = Math.round((seconds / 3600) * 2) / 2
  return `${Number.isInteger(hours) ? hours.toFixed(0) : hours.toFixed(1)}h`
}

const columns = computed(() => {
  const hltb = props.rom.hltb || {}
  return ([
    ['Main story', hltb.main_story, hltb.main_story_count],
    ['Main + extra', hltb.main_plus_extra, hltb.main_plus_extra_count],
    ['Completionist', hltb.completionist, hltb.completionist_count],
    ['All styles', hltb.all_styles, hltb.all_styles_count],
  ] as Array<[string, number | string | undefined, number | string | undefined]>)
    .filter(([, value]) => Number(value) > 0)
})
</script>

<template>
  <section v-if="columns.length" class="hltb-block">
    <h2 class="section-title"><AppIcon name="clock" /> How long to beat</h2>
    <div class="hltb">
      <div v-for="[label, value, count] in columns" :key="label" class="hltb-item">
        <div class="k">{{ label }}</div>
        <div class="v">{{ shortDuration(Number(value)) }}</div>
        <div v-if="count" class="sub">{{ Number(count).toLocaleString() }} players</div>
      </div>
    </div>
  </section>
</template>
