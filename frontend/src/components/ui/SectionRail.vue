<script setup lang="ts">
import { ref } from 'vue'
import AppIcon from './AppIcon.vue'

withDefaults(defineProps<{ title: string; count?: string | number; allHref?: string }>(), {
  count: '',
  allHref: '',
})

const track = ref<HTMLElement | null>(null)
function scroll(direction: 1 | -1): void {
  track.value?.scrollBy({ left: direction * Math.max(360, track.value.clientWidth * 0.8), behavior: 'smooth' })
}
</script>

<template>
  <section class="rail">
    <div class="rail-head">
      <h2>{{ title }}</h2>
      <span v-if="count !== ''" class="count">{{ count }}</span>
      <div class="more">
        <slot name="more" />
        <button class="icon-btn small" type="button" title="Scroll left" aria-label="Scroll left" @click="scroll(-1)">
          <span class="rotate-180"><AppIcon name="arrow" :size="15" /></span>
        </button>
        <button class="icon-btn small" type="button" title="Scroll right" aria-label="Scroll right" @click="scroll(1)">
          <AppIcon name="arrow" :size="15" />
        </button>
        <RouterLink v-if="allHref" class="btn small ghost" :to="allHref">See all</RouterLink>
      </div>
    </div>
    <div ref="track" class="rail-track">
      <slot />
    </div>
  </section>
</template>
