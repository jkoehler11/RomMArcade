<script setup lang="ts">
/**
 * The installed games, one after another, over the whole screen: their banners,
 * or their videos.  Any input ends it, which is up to whoever put it there.
 */
import { onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { useQueryClient } from '@tanstack/vue-query'
import { api } from '@/api/client'
import { keys } from '@/api/keys'
import type { Rom, RomDetail } from '@/api/types'
import GameVideo from './GameVideo.vue'

const props = defineProps<{ games: Rom[]; videos: boolean; sound: boolean }>()

const ART_MS = 12_000
/** A video that has not started by now is not going to. */
const START_MS = 8_000
/** Videos end by themselves; a long one goes on to the next game. */
const VIDEO_MS = 90_000
const RETRY_MS = 5_000
/** How many games in a row are asked about before one without a video will do. */
const TRIES = 8

interface Slide {
  game: Rom
  platform: string
  picture: string
  /** The game has no banner, so this is its cover, shown whole. */
  cover: boolean
  clip: string
}

const client = useQueryClient()
const slide = shallowRef<Slide | null>(null)
const shown = ref(0)
const playing = ref(false)
let gone = false
let moving = false
let timer: number | undefined
let ahead: Promise<Slide | null> | undefined

// ------------------------------------------------------- the next game ---
/** Games RomM has no video of, once asked. */
const silent = new Set<number>()
let bag: Rom[] = []
let last = 0

/** Every game once, in no order, before any comes again. */
function draw(): Rom | undefined {
  if (!bag.length) {
    const able = props.videos ? props.games.filter((game) => !silent.has(game.id)) : []
    bag = [...(able.length ? able : props.games)]
    for (let at = bag.length - 1; at > 0; at -= 1) {
      const other = Math.floor(Math.random() * (at + 1))
      ;[bag[at], bag[other]] = [bag[other]!, bag[at]!]
    }
    if (bag.length > 1 && bag[bag.length - 1]!.id === last) bag.unshift(bag.pop()!)
  }
  const game = bag.pop()
  last = game?.id ?? 0
  return game
}

/** Whether a picture is there; it is then ready to show without a wait. */
function loads(src: string): Promise<boolean> {
  return new Promise((resolve) => {
    const image = new Image()
    image.onload = () => resolve(true)
    image.onerror = () => resolve(false)
    image.src = src
  })
}

async function picture(game: Rom, detail: RomDetail | null): Promise<{ picture: string; cover: boolean } | null> {
  const banner = detail?.hero && detail.hero_source !== 'cover' ? detail.hero : ''
  if (banner && await loads(banner)) return { picture: banner, cover: false }
  const cover = game.cover ? `/api/cover/${game.id}?size=large` : ''
  if (cover && await loads(cover)) return { picture: cover, cover: true }
  return null
}

async function find(): Promise<Slide | null> {
  const wantsVideo = props.videos && props.games.some((game) => !silent.has(game.id))
  let still: Slide | null = null
  for (let tries = 0; tries < TRIES && !gone; tries += 1) {
    const game = draw()
    if (!game) break
    const detail = await client.fetchQuery({
      queryKey: keys.rom(game.id),
      queryFn: () => api.rom(game.id).then((answer) => answer.rom),
      staleTime: 300_000,
      retry: false,
    }).catch(() => null)
    const clip = (wantsVideo && detail?.video) || ''
    if (detail && !detail.video) silent.add(game.id)
    if (still && !clip && detail) continue
    const found = await picture(game, detail ?? null)
    if (found || clip) {
      still = {
        game,
        platform: String(game.platform_name || detail?.platform_name || ''),
        picture: found?.picture ?? '',
        cover: Boolean(found?.cover),
        clip,
      }
    }
    // No answer means RomM is away, and the other games would each wait for it too.
    if (clip || !detail || (still && !wantsVideo)) break
  }
  return still
}

// ------------------------------------------------------------- showing ---
function after(ms: number): void {
  if (timer !== undefined) window.clearTimeout(timer)
  timer = gone ? undefined : window.setTimeout(() => { void next() }, ms)
}

async function next(): Promise<void> {
  if (timer !== undefined) window.clearTimeout(timer)
  timer = undefined
  if (moving) return
  moving = true
  const found = await (ahead ?? find())
  ahead = undefined
  moving = false
  if (gone) return
  if (!found) {
    after(RETRY_MS)
    return
  }
  playing.value = false
  slide.value = found
  shown.value += 1
  after(found.clip ? START_MS : ART_MS)
  ahead = find()
}

function onPlaying(on: boolean): void {
  // One that stalls and goes on has started already.
  if (on === playing.value) return
  playing.value = on
  after(on ? VIDEO_MS : ART_MS)
}

onMounted(() => { void next() })
onBeforeUnmount(() => {
  gone = true
  if (timer !== undefined) window.clearTimeout(timer)
})
</script>

<template>
  <div class="bp-saver" aria-hidden="true">
    <Transition name="bp-saver">
      <div v-if="slide" :key="shown" class="bp-saver-slide" :class="{ playing: playing && slide.clip, cover: slide.cover }">
        <img v-if="slide.picture" class="bp-saver-back" :src="slide.picture" alt="">
        <img v-if="slide.picture" class="bp-saver-art" :src="slide.picture" alt="">
        <GameVideo v-if="slide.clip" :src="slide.clip" :sound="sound" once @playing="onPlaying" @ended="next()" />
        <!-- It changes sides, so nothing stays in one place on the screen. -->
        <p class="bp-saver-name" :class="{ right: shown % 2 === 0 }">
          <strong>{{ slide.game.name }}</strong><span v-if="slide.platform">{{ slide.platform }}</span>
        </p>
      </div>
    </Transition>
  </div>
</template>
