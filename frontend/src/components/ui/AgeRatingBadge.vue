<script setup lang="ts">
import { computed } from 'vue'
import { ratingPlaque, type AgeRating } from '@/lib/ageRatings'
import AppIcon from './AppIcon.vue'

const props = defineProps<{ rating: AgeRating }>()

const plaque = computed(() => ratingPlaque(props.rating))
const label = computed(() => props.rating.label || props.rating.rating || '')
/** One letter fills the plaque; `MA15+` has to fit the same width. */
const textSize = computed(() => [23, 23, 19, 15, 12, 10][plaque.value?.text.length || 0])
const textY = computed(() => (plaque.value?.board ? 16.5 : 22.5))
</script>

<template>
  <svg
    v-if="plaque"
    class="age-rating"
    viewBox="0 0 34 45"
    width="34"
    height="45"
    role="img"
    :aria-label="label"
  >
    <title>{{ label }}</title>
    <rect x=".75" y=".75" width="32.5" height="43.5" rx="4" :fill="plaque.fill" stroke="rgba(255, 255, 255, .38)" stroke-width="1.5" />
    <text
      class="age-rating-value"
      x="17"
      :y="textY"
      :fill="plaque.ink"
      :font-size="textSize"
      text-anchor="middle"
      dominant-baseline="central"
    >{{ plaque.text }}</text>
    <template v-if="plaque.board">
      <path d="M1.5 32h31v8a3.5 3.5 0 0 1-3.5 3.5H5A3.5 3.5 0 0 1 1.5 40z" fill="#0b0d12" />
      <text
        class="age-rating-board"
        x="17"
        y="38"
        fill="#f6f8fb"
        :font-size="plaque.board.length > 4 ? 6.4 : 9"
        text-anchor="middle"
        dominant-baseline="central"
      >{{ plaque.board }}</text>
    </template>
  </svg>
  <span v-else class="info-chip age-rating-chip"><AppIcon name="shield" :size="13" /> {{ label }}</span>
</template>

<style scoped>
.age-rating { flex: none; display: block; }
.age-rating text { font-family: Arial, Helvetica, sans-serif; font-weight: 800; }
.age-rating-value { letter-spacing: -.03em; }
.age-rating-chip { gap: 5px; }
</style>
