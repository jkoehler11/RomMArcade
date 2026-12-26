<script setup lang="ts">
/**
 * What is known about the highlighted game.
 *
 * Its name and cover come with the list, so they follow the ring at once.  The
 * rest is a question to RomM, asked when the ring has rested on the game for a
 * moment: a held direction does not ask about every game it passes.
 */
import { computed, ref, shallowRef, watch } from 'vue'
import { refDebounced, useElementSize, useTimeoutFn } from '@vueuse/core'
import type { Rom, RomDetail } from '@/api/types'
import GameHeroStats from '@/components/game/GameHeroStats.vue'
import StockBanner from '@/components/game/StockBanner.vue'
import CoverImage from '@/components/ui/CoverImage.vue'
import { useRomQuery } from '@/composables/queries'
import { fmtBytes } from '@/lib/format'
import GameVideo from './GameVideo.vue'
import type { Theme } from './theme'

const REST_MS = 250

const props = defineProps<{ game: Rom; videos: boolean; sound: boolean; video: Theme['video'] }>()
const rested = refDebounced(computed(() => props.game.id), REST_MS)
const { rom: loaded } = useRomQuery(() => rested.value)
/** The last answer can still be the game before. */
const detail = computed(() => (loaded.value && Number(loaded.value.id) === Number(props.game.id) ? loaded.value : null))

/**
 * The banner stays up, dimmed, until the next game's own is known: most of the
 * screen going dark at every step down the list would flicker.
 */
const banner = shallowRef<RomDetail | null>(null)
const artFailed = ref(false)
watch(detail, (rom) => {
  if (!rom || rom.id === banner.value?.id) return
  artFailed.value = false
  banner.value = rom
}, { immediate: true })
const waiting = computed(() => Number(banner.value?.id) !== Number(props.game.id))
const art = computed(() => (banner.value?.hero && !artFailed.value ? banner.value.hero : ''))

/** The game the ring has stayed on long enough for its video. */
const stayed = ref<Rom['id'] | null>(null)
const { start: wait } = useTimeoutFn(() => { stayed.value = props.game.id }, () => props.video.delay * 1000)
watch(() => props.game.id, () => { stayed.value = null; wait() })
const clip = computed(() => (props.videos && stayed.value === props.game.id && detail.value?.video) || '')
const playing = ref(false)
watch(clip, () => { playing.value = false })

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
    ['Size', props.game.installed ? '' : fmtBytes(props.game.size)],
  ].map(([label, value]) => ({ label: String(label), value: String(value || '').trim() })).filter((fact) => fact.value)
})

/** The video ends where the words begin, and how tall they are differs by game. */
const words = ref<HTMLElement | null>(null)
const { height: wordsHeight } = useElementSize(words, undefined, { box: 'border-box' })
</script>

<template>
  <article class="bp-info" :aria-label="game.name" :style="wordsHeight ? { '--words': `${Math.ceil(wordsHeight)}px` } : undefined">
    <div class="bp-banner" :class="{ waiting, playing }" :data-video-fit="video.fit" aria-hidden="true">
      <Transition name="bp-fade">
        <img v-if="art" :key="art" class="bp-info-art" :src="art" alt="" @error="artFailed = true">
        <StockBanner v-else-if="banner" :key="`stock-${banner.id}`" class="bp-info-art" :rom="banner" />
      </Transition>
      <GameVideo v-if="clip" :key="clip" :src="clip" :sound="sound" @playing="(on) => { playing = on }" />
    </div>
    <div ref="words" class="bp-info-body">
      <CoverImage :key="game.id" :rom="game" size="large" loading="eager" />
      <div class="bp-info-text">
        <h2>{{ game.name }}</h2>
        <GameHeroStats v-if="detail" :rom="detail" not-played />
        <dl v-if="facts.length" class="bp-facts">
          <div v-for="fact in facts" :key="fact.label"><dt>{{ fact.label }}</dt><dd>{{ fact.value }}</dd></div>
        </dl>
        <p v-if="detail?.summary" class="bp-info-summary">{{ detail.summary }}</p>
      </div>
    </div>
  </article>
</template>
