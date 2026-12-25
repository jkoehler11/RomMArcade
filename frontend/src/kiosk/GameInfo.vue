<script setup lang="ts">
/**
 * What is known about the highlighted game.
 *
 * Its name and cover come with the list, so they follow the ring at once.  The
 * rest is a question to RomM, asked when the ring has rested on the game for a
 * moment: a held direction does not ask about every game it passes.
 */
import { computed, ref, watch } from 'vue'
import { refDebounced } from '@vueuse/core'
import type { Rom } from '@/api/types'
import GameHeroStats from '@/components/game/GameHeroStats.vue'
import StockBanner from '@/components/game/StockBanner.vue'
import CoverImage from '@/components/ui/CoverImage.vue'
import { useRomQuery } from '@/composables/queries'

const REST_MS = 250

const props = defineProps<{ game: Rom }>()
const rested = refDebounced(computed(() => props.game.id), REST_MS)
const { rom: loaded } = useRomQuery(() => rested.value)
/** The last answer can still be the game before. */
const detail = computed(() => (loaded.value && Number(loaded.value.id) === Number(props.game.id) ? loaded.value : null))

const artFailed = ref(false)
watch(() => props.game.id, () => { artFailed.value = false })
const art = computed(() => (detail.value?.hero && !artFailed.value ? detail.value.hero : ''))

const facts = computed(() => {
  const rom = detail.value
  const developer = (rom?.developers || [])[0]
  const publisher = (rom?.publishers || [])[0]
  return [
    ['Released', rom?.release_year],
    ['Developer', developer],
    ['Publisher', publisher === developer ? '' : publisher],
    ['Genre', (rom?.genres || props.game.genres || []).slice(0, 2).join(', ')],
    ['Players', rom?.players],
  ].map(([label, value]) => ({ label: String(label), value: String(value || '').trim() })).filter((fact) => fact.value)
})
</script>

<template>
  <article class="bp-info" :aria-label="game.name">
    <Transition name="bp-fade">
      <img v-if="art" :key="art" class="bp-info-art" :src="art" alt="" @error="artFailed = true">
      <StockBanner v-else-if="detail" :key="`stock-${detail.id}`" class="bp-info-art" :rom="detail" />
    </Transition>
    <div class="bp-info-body">
      <CoverImage :key="game.id" :rom="game" size="large" loading="eager" />
      <div class="bp-info-text">
        <h2>{{ game.name }}</h2>
        <GameHeroStats v-if="detail" :rom="detail" not-played />
        <dl v-if="facts.length" class="bp-facts">
          <div v-for="fact in facts" :key="fact.label"><dt>{{ fact.label }}</dt><dd>{{ fact.value }}</dd></div>
        </dl>
      </div>
      <p v-if="detail?.summary" class="bp-info-summary">{{ detail.summary }}</p>
    </div>
  </article>
</template>
