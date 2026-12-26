<script setup lang="ts">
/**
 * The controller in hand, and what each of its buttons does: in this platform's
 * games, where that is known, and in Big Picture.
 */
import { computed, onMounted, ref } from 'vue'
import { CONTROLLER_PROFILE_NAMES, type ControllerProfile } from '@/lib/controllerProfile'
import { remoteKeys, type PadLayout, type PadPlace } from '@/lib/padLayouts'
import { isTv } from '@/lib/tauri'

const props = defineProps<{
  profile: string
  /** The platform the view was opened from; empty for none. */
  platform: string
  layout?: PadLayout
  /** Start ends a running game before the game gets to use it. */
  startEnds: boolean
}>()
const emit = defineEmits<{ close: [] }>()

type Tab = 'game' | 'app'
const kind = computed<ControllerProfile>(() => (Object.hasOwn(CONTROLLER_PROFILE_NAMES, props.profile) ? props.profile as ControllerProfile : 'generic'))
/** A TV without a controller has its remote, whose keys arrive as a keyboard's. */
const remote = computed(() => kind.value === 'keyboard' && isTv())
const gamepad = computed(() => !['arcade', 'keyboard'].includes(kind.value))
const nintendo = computed(() => kind.value === 'nintendo')
const playstation = computed(() => kind.value === 'playstation')
// A stick's and a keyboard's buttons differ from one to the next.
const known = computed(() => Boolean(remote.value ? props.platform : gamepad.value && props.layout))
const inGame = computed(() => remoteKeys(props.layout))
const tab = ref<Tab>(known.value ? 'game' : 'app')

const NAMES: Record<'xbox' | 'playstation' | 'nintendo', Record<PadPlace, string>> = {
  xbox: { south: 'A', east: 'B', west: 'X', north: 'Y', l1: 'LB', r1: 'RB', l2: 'LT', r2: 'RT', select: 'Back', start: 'Start', dpad: 'D-pad', left: 'Left stick', right: 'Right stick' },
  playstation: { south: 'Cross', east: 'Circle', west: 'Square', north: 'Triangle', l1: 'L1', r1: 'R1', l2: 'L2', r2: 'R2', select: 'Select', start: 'Start', dpad: 'D-pad', left: 'Left stick', right: 'Right stick' },
  nintendo: { south: 'B', east: 'A', west: 'Y', north: 'X', l1: 'L', r1: 'R', l2: 'ZL', r2: 'ZR', select: '-', start: '+', dpad: 'D-pad', left: 'Left stick', right: 'Right stick' },
}
const names = computed(() => NAMES[playstation.value ? 'playstation' : nintendo.value ? 'nintendo' : 'xbox'])

const appLayout = computed<PadLayout>(() => {
  const accept = 'Open or play. Hold: menu'
  const back = 'Back. Hold: exit'
  return {
    dpad: 'Move', left: 'Move', l1: 'Previous tab', r1: 'Next tab', start: 'Leave Big Picture',
    south: nintendo.value ? back : accept,
    east: nintendo.value ? accept : back,
  }
})
const layout = computed<PadLayout>(() => {
  if (tab.value === 'app') return appLayout.value
  return props.startEnds ? { ...props.layout, start: 'Ends the game' } : props.layout ?? {}
})

interface Row { place: PadPlace; name: string; does: string; x: number; y: number }

/** Where the parts sit on the drawing, which is 1600 by 760. */
const at = computed<Record<PadPlace, [number, number]>>(() => {
  const low = playstation.value
  return {
    l2: [585, 172], r2: [1015, 172], l1: [585, 222], r1: [1015, 222],
    south: [1005, 372], east: [1052, 325], north: [1005, 278], west: [958, 325],
    select: low ? [690, 275] : [745, 318], start: low ? [910, 275] : [855, 318],
    dpad: low ? [595, 325] : [698, 440], left: low ? [698, 440] : [595, 325], right: [902, 440],
  }
})
const faces: PadPlace[] = ['north', 'east', 'south', 'west']
const upperLeft = computed<PadPlace>(() => (playstation.value ? 'dpad' : 'left'))
const lowerLeft = computed<PadPlace>(() => (playstation.value ? 'left' : 'dpad'))

/** A button called the same in the game is named once. */
const row = (place: PadPlace, x: number, y: number): Row => {
  const does = layout.value[place] ?? ''
  const name = names.value[place]
  return { place, name: does === name && !faces.includes(place) ? '' : name, does, x, y }
}
const shown = (rows: Row[]): Row[] => rows.filter((one) => one.does)
const leftRows = computed(() => shown([row('l2', 400, 172), row('l1', 400, 250), row(upperLeft.value, 400, 350)]))
const rightRows = computed(() => shown([
  row('r2', 1200, 132), row('r1', 1200, 210),
  row('north', 1200, 304), row('east', 1200, 372), row('south', 1200, 440), row('west', 1200, 508),
]))
const topRows = computed(() => shown([row('select', 745, 70), row('start', 855, 70)]))
const bottomRows = computed(() => shown([row(lowerLeft.value, 698, 700), row('right', 902, 700)]))
const firstFace = computed(() => rightRows.value.filter((one) => faces.includes(one.place)))

const wide = (text: string): number => Math.max(44, text.length * 15 + 26)
/** The plain list, for a stick or a keyboard, and for whoever listens to it. */
const list = computed<Array<{ name: string; does: string }>>(() => {
  if (remote.value) {
    return tab.value === 'game'
      ? inGame.value.keys
      : [{ name: 'Arrows', does: 'Move' }, { name: 'OK', does: 'Open or play. Hold: menu' }, { name: 'Back', does: 'Back' }]
  }
  if (kind.value === 'arcade') {
    return [
      { name: 'Stick', does: 'Move' }, { name: 'Button 1', does: 'Open or play. Hold: menu' }, { name: 'Button 2', does: 'Back. Hold: exit' },
      { name: 'L button', does: 'Previous tab' }, { name: 'R button', does: 'Next tab' }, { name: 'Start', does: 'Leave Big Picture' },
    ]
  }
  if (kind.value === 'keyboard') {
    return [
      { name: 'Arrows', does: 'Move' }, { name: 'Enter', does: 'Open or play. Hold: menu' }, { name: 'Esc', does: 'Back' },
      { name: '[ and ]', does: 'Previous and next tab' }, { name: 'Page Up and Down', does: 'Ten games at a time' }, { name: '1', does: 'Leave Big Picture' },
    ]
  }
  return [...topRows.value, ...leftRows.value, ...rightRows.value, ...bottomRows.value]
})
const note = computed(() => {
  if (remote.value) {
    if (tab.value === 'app') return ''
    return `${inGame.value.missing} RetroArch's usual setup: other emulators, and buttons you changed, can differ.`
  }
  if (tab.value === 'game') return 'The usual layout. Buttons you changed in the emulator or a game are not shown here.'
  if (!gamepad.value) return `What the buttons do in a game depends on how your ${kind.value === 'arcade' ? 'joystick' : 'keyboard'} is set up, so only Big Picture's are shown.`
  if (props.platform && !known.value) return `What the buttons do in ${props.platform} games differs, so only Big Picture's are shown.`
  return ''
})

const root = ref<HTMLElement | null>(null)
onMounted(() => root.value?.querySelector<HTMLElement>('button')?.focus({ preventScroll: true }))
/** The shoulders turn the tabs, as they do in a list. */
function turn(): void {
  if (known.value) root.value?.querySelector<HTMLElement>('[role=tab][aria-selected=false]')?.focus()
}
defineExpose({ turn })
</script>

<template>
  <section ref="root" class="bp-pad" role="dialog" aria-modal="true" aria-label="Controller layout" :data-pad="remote ? 'remote' : kind">
    <header class="bp-pad-head">
      <h2>{{ remote ? 'TV remote' : CONTROLLER_PROFILE_NAMES[kind] }}</h2>
      <div v-if="known" class="bp-tabs" role="tablist">
        <button type="button" class="bp-tab" role="tab" :aria-selected="tab === 'game'" @focus="tab = 'game'" @click="tab = 'game'">{{ platform }} games</button>
        <button type="button" class="bp-tab" role="tab" :aria-selected="tab === 'app'" @focus="tab = 'app'" @click="tab = 'app'">Big Picture</button>
      </div>
      <button type="button" class="btn small ghost" @click="emit('close')">Close</button>
    </header>

    <svg v-if="gamepad" class="bp-pad-art" viewBox="0 0 1600 760" aria-hidden="true">
      <g class="shoulders">
        <rect x="525" y="150" width="120" height="66" rx="26" :class="{ used: layout.l2 }" />
        <rect x="955" y="150" width="120" height="66" rx="26" :class="{ used: layout.r2 }" />
        <rect x="510" y="204" width="150" height="50" rx="20" :class="{ used: layout.l1 }" />
        <rect x="940" y="204" width="150" height="50" rx="20" :class="{ used: layout.r1 }" />
      </g>
      <path
        class="body"
        :d="playstation
          ? 'M560 232 C600 214 660 218 690 232 L910 232 C940 218 1000 214 1040 232 C1092 256 1140 440 1146 560 C1150 646 1084 668 1046 604 C1018 556 1000 512 962 500 L638 500 C600 512 582 556 554 604 C516 668 450 646 454 560 C460 440 508 256 560 232Z'
          : 'M545 240 C590 212 665 216 705 236 L895 236 C935 216 1010 212 1055 240 C1112 280 1150 456 1140 566 C1132 640 1066 640 1024 588 C990 546 958 520 914 520 L686 520 C642 520 610 546 576 588 C534 640 468 640 460 566 C450 456 488 280 545 240Z'"
      />
      <rect v-if="playstation" class="touchpad" x="718" y="248" width="164" height="92" rx="12" />
      <circle v-else class="guide" cx="800" cy="272" r="17" />

      <g class="lines">
        <path v-for="one in leftRows" :key="one.place" :d="`M${one.x + 16} ${one.y} L${one.x + 60} ${one.y} L${at[one.place][0]} ${at[one.place][1]}`" />
        <path v-for="one in rightRows.filter((r) => !faces.includes(r.place))" :key="one.place" :d="`M${one.x - 16} ${one.y} L${one.x - 60} ${one.y} L${at[one.place][0]} ${at[one.place][1]}`" />
        <path v-for="one in [...topRows, ...bottomRows]" :key="one.place" :d="`M${at[one.place][0]} ${at[one.place][1]} L${one.x} ${one.y + (one.y < 300 ? 26 : -26)}`" />
        <template v-if="firstFace.length">
          <path :d="`M1184 ${firstFace[0]!.y - 22} L1172 ${firstFace[0]!.y - 22} L1172 ${firstFace[firstFace.length - 1]!.y + 22} L1184 ${firstFace[firstFace.length - 1]!.y + 22}`" />
          <path :d="`M1172 ${(firstFace[0]!.y + firstFace[firstFace.length - 1]!.y) / 2} L1090 325`" />
        </template>
      </g>

      <g v-for="stick in (['left', 'right'] as const)" :key="stick" class="stick" :class="{ used: layout[stick] }">
        <circle :cx="at[stick][0]" :cy="at[stick][1]" r="47" /><circle class="cap" :cx="at[stick][0]" :cy="at[stick][1]" r="31" />
      </g>
      <path
        class="cross" :class="{ used: layout.dpad }"
        :transform="`translate(${at.dpad[0]} ${at.dpad[1]})`"
        d="M-15 -44 h30 v29 h29 v30 h-29 v29 h-30 v-29 h-29 v-30 h29z"
      />
      <rect v-for="small in (['select', 'start'] as const)" :key="small" class="small" :class="{ used: layout[small] }" :x="at[small][0] - 17" :y="at[small][1] - 9" width="34" height="18" rx="9" />
      <g v-for="face in faces" :key="face" class="face" :class="{ used: layout[face] }" :data-face="face" :transform="`translate(${at[face][0]} ${at[face][1]})`">
        <circle r="26" />
        <template v-if="playstation">
          <path v-if="face === 'south'" class="mark" d="M-9 -9 L9 9 M9 -9 L-9 9" />
          <circle v-else-if="face === 'east'" class="mark" r="10" />
          <rect v-else-if="face === 'west'" class="mark" x="-9" y="-9" width="18" height="18" />
          <path v-else class="mark" d="M0 -11 L11 8 L-11 8Z" />
        </template>
        <text v-else y="9" text-anchor="middle">{{ names[face] }}</text>
      </g>

      <g class="words">
        <g v-for="one in leftRows" :key="one.place" :transform="`translate(${one.x} ${one.y})`">
          <text y="-4" text-anchor="end" class="does">{{ one.does }}</text><text y="26" text-anchor="end" class="name">{{ one.name }}</text>
        </g>
        <g v-for="one in rightRows" :key="one.place" :transform="`translate(${one.x} ${one.y})`">
          <template v-if="faces.includes(one.place)">
            <rect class="tag" :data-face="one.place" x="0" y="-24" :width="wide(one.name)" height="44" rx="12" />
            <text class="tag-name" :x="wide(one.name) / 2" y="7" text-anchor="middle">{{ one.name }}</text>
            <text class="does" :x="wide(one.name) + 16" y="8">{{ one.does === one.name ? '' : one.does.split('. ')[0] }}<tspan v-if="one.does.includes('. ')" class="more" :x="wide(one.name) + 16" dy="27">{{ one.does.split('. ')[1] }}</tspan></text>
          </template>
          <template v-else><text y="-4" class="does">{{ one.does }}</text><text y="26" class="name">{{ one.name }}</text></template>
        </g>
        <g v-for="(one, side) in topRows" :key="one.place" :transform="`translate(${one.x} ${one.y})`">
          <text :x="one.place === 'select' ? 14 : -14" y="-16" :text-anchor="one.place === 'select' ? 'end' : 'start'" class="does" :data-side="side">{{ one.does }}</text>
          <text :x="one.place === 'select' ? 14 : -14" y="14" :text-anchor="one.place === 'select' ? 'end' : 'start'" class="name">{{ one.name }}</text>
        </g>
        <g v-for="one in bottomRows" :key="one.place" :transform="`translate(${one.x} ${one.y})`">
          <text :x="one.place === 'right' ? -14 : 14" y="6" :text-anchor="one.place === 'right' ? 'start' : 'end'" class="does">{{ one.does }}</text>
          <text :x="one.place === 'right' ? -14 : 14" y="36" :text-anchor="one.place === 'right' ? 'start' : 'end'" class="name">{{ one.name }}</text>
        </g>
      </g>
    </svg>

    <div v-else class="bp-pad-plain">
      <svg v-if="kind === 'arcade'" viewBox="0 0 700 420" aria-hidden="true">
        <rect class="body" x="20" y="60" width="660" height="330" rx="36" />
        <circle class="well" cx="170" cy="235" r="62" /><path class="shaft" d="M170 235 L170 140" /><circle class="ball" cx="170" cy="118" r="42" />
        <g v-for="n in 8" :key="n" class="face" :class="{ used: n < 3 }" :transform="`translate(${n < 5 ? 235 + n * 95 : 222 + (n - 4) * 95} ${n < 5 ? 285 - (n > 1 ? 22 : 0) : 185 - (n > 5 ? 22 : 0)})`">
          <circle r="37" /><text v-if="n < 3" y="10" text-anchor="middle">{{ n }}</text>
        </g>
        <rect class="small used" x="590" y="84" width="60" height="22" rx="11" />
      </svg>
      <svg v-else-if="remote" class="remote" viewBox="0 0 300 640" aria-hidden="true">
        <rect class="body" x="40" y="10" width="220" height="620" rx="64" />
        <circle class="well" cx="150" cy="170" r="88" /><circle class="ok" cx="150" cy="170" r="42" />
        <text x="150" y="179" text-anchor="middle">OK</text>
        <path v-for="turn in [0, 90, 180, 270]" :key="turn" class="arrow" d="M-11 6 L0 -6 L11 6" :transform="`translate(150 170) rotate(${turn}) translate(0 -65)`" />
        <circle class="ok" cx="98" cy="320" r="34" /><path class="arrow" d="M106 304 L88 320 L106 336" />
        <circle class="idle" cx="202" cy="320" r="34" />
        <circle v-for="n in 4" :key="n" class="idle" :cx="n % 2 ? 98 : 202" :cy="n < 3 ? 412 : 504" r="34" />
      </svg>
      <svg v-else viewBox="0 0 700 420" aria-hidden="true">
        <rect class="body" x="20" y="40" width="660" height="350" rx="26" />
        <g v-for="key in [['Esc', 50, 70, 80], ['1', 142, 70, 60], ['[', 380, 140, 56], [']', 446, 140, 56], ['Enter', 420, 210, 110], ['PgUp', 570, 70, 84], ['PgDn', 570, 140, 84]]" :key="String(key[0])" class="key" :transform="`translate(${key[1]} ${key[2]})`">
          <rect :width="Number(key[3])" height="56" rx="10" /><text :x="Number(key[3]) / 2" y="36" text-anchor="middle">{{ key[0] }}</text>
        </g>
        <g v-for="key in [[0, 1, 'M10 -6 L-6 0 L10 6'], [1, 0, 'M-6 8 L0 -8 L6 8'], [1, 1, 'M-6 -8 L0 8 L6 -8'], [2, 1, 'M-10 -6 L6 0 L-10 6']]" :key="String(key)" class="key" :transform="`translate(${464 + Number(key[0]) * 64} ${278 + Number(key[1]) * 52})`">
          <rect width="58" height="46" rx="10" /><path :d="String(key[2])" transform="translate(29 23)" />
        </g>
      </svg>
      <dl><div v-for="one in list" :key="one.name"><dt><kbd class="keycap">{{ one.name }}</kbd></dt><dd>{{ one.does }}</dd></div></dl>
    </div>
    <ul v-if="gamepad" class="sr-only"><li v-for="(one, index) in list" :key="index">{{ one.name ? `${one.name}: ` : '' }}{{ one.does }}</li></ul>
    <p class="bp-pad-note">{{ note }}</p>
  </section>
</template>
