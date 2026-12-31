<script setup lang="ts">
/**
 * The setup's third step (#268): read the library from RomM and show how far
 * that is.  An empty library, a failed read and a slow one each say what
 * happened, and none of them stops the setup.
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { api, ApiError } from '@/api/client'
import { said } from '@/lib/said'
import AppIcon from '@/components/ui/AppIcon.vue'

const emit = defineEmits<{ back: []; next: [] }>()

const POLL_MS = 400
/** After this long the step says why, and offers to go on. */
const SLOW_MS = 12_000

type Phase = 'reading' | 'done' | 'failed'
const phase = ref<Phase>('reading')
const slow = ref(false)
const read = ref(0)
const total = ref(0)
const games = ref(0)
const platforms = ref(0)
const problem = ref('')
const refused = ref(false)
let pollTimer: ReturnType<typeof setTimeout> | undefined
let slowTimer: ReturnType<typeof setTimeout> | undefined
let gone = false

const count = (value: number, one: string, many: string) => `${value.toLocaleString()} ${value === 1 ? one : many}`
const percent = computed(() => (total.value ? Math.round((read.value / total.value) * 100) : 0))
const line = computed(() => (total.value
  ? `Read ${read.value.toLocaleString()} of ${count(total.value, 'entry', 'entries')}`
  : 'Asking RomM what it has…'))

function stopTimers(): void {
  clearTimeout(pollTimer)
  clearTimeout(slowTimer)
}

async function poll(): Promise<void> {
  try {
    const now = await api.libraryProgress()
    if (gone || phase.value !== 'reading') return
    if (now.reading) {
      read.value = now.read
      total.value = now.total
    }
  } catch {
    // The read itself says what went wrong.
  }
  if (!gone && phase.value === 'reading') pollTimer = setTimeout(poll, POLL_MS)
}

async function start(): Promise<void> {
  stopTimers()
  phase.value = 'reading'
  slow.value = false
  read.value = 0
  total.value = 0
  pollTimer = setTimeout(poll, POLL_MS)
  slowTimer = setTimeout(() => { slow.value = true }, SLOW_MS)
  try {
    const library = await api.readLibrary()
    games.value = library.games
    platforms.value = library.platforms
    phase.value = 'done'
  } catch (error) {
    refused.value = error instanceof ApiError && [401, 403].includes(error.status)
    problem.value = said(error)
    phase.value = 'failed'
  } finally {
    stopTimers()
  }
}

onMounted(start)
onBeforeUnmount(() => {
  gone = true
  stopTimers()
})
</script>

<template>
  <div class="card setup-card" data-test="library-step">
    <h2>3 · Your library</h2>
    <p class="sub">RomMArcade reads the list of games from RomM. No game is downloaded.</p>

    <template v-if="phase === 'reading'">
      <div
        class="read-bar"
        :class="{ waiting: !total }"
        role="progressbar"
        aria-label="Reading the library"
        aria-valuemin="0"
        aria-valuemax="100"
        :aria-valuenow="total ? percent : undefined"
        :aria-valuetext="line"
      ><i :style="total ? { width: `${percent}%` } : undefined" /></div>
      <p class="hint" data-test="library-line">{{ line }}</p>
      <p v-if="slow" class="hint" role="status" data-test="library-slow">This is taking a while. RomM may be busy, or the library is large. You can wait, or go on while RomMArcade keeps reading.</p>
    </template>
    <p v-else-if="phase === 'failed'" class="hint bad" role="alert" data-test="library-problem">
      {{ problem }} The library isn't loaded yet.
      {{ refused ? 'Go back and sign in again.' : 'Check that RomM is running, then try again. You can also go on, and RomMArcade asks again when it opens.' }}
    </p>
    <p v-else-if="!games" class="hint" role="status" data-test="empty-library">RomM is connected, but it has no games yet. Go on, then add games in RomM; they show up in RomMArcade by themselves.</p>
    <p v-else class="read-total" role="status" data-test="library-total">{{ count(games, 'game', 'games') }} on {{ count(platforms, 'platform', 'platforms') }}</p>

    <div class="row end" style="margin-top:18px">
      <button class="btn" :class="refused && phase === 'failed' ? 'primary' : 'ghost'" type="button" data-test="library-back" @click="emit('back')">
        {{ refused && phase === 'failed' ? 'Sign in again' : 'Back' }}
      </button>
      <template v-if="phase === 'failed'">
        <button class="btn" type="button" data-test="library-skip" @click="emit('next')">Go on without it</button>
        <button class="btn" :class="{ primary: !refused }" type="button" data-test="library-retry" @click="start"><AppIcon name="refresh" /> Try again</button>
      </template>
      <button v-else-if="phase === 'reading' && slow" class="btn" type="button" data-test="library-skip" @click="emit('next')">Go on without waiting</button>
      <button v-else class="btn primary" type="button" data-test="library-next" :disabled="phase === 'reading'" @click="emit('next')">
        <span v-if="phase === 'reading'" class="spinner" /> Continue <AppIcon name="arrow" />
      </button>
    </div>
  </div>
</template>

<style scoped>
.setup-card { padding: 24px; }
.setup-card h2 { margin: 0 0 4px; font-size: 20px; }
.setup-card > .hint { margin-top: 12px; }
.read-bar { height: 8px; margin: 18px 0 0; border-radius: 8px; background: var(--panel-3); overflow: hidden; }
.read-bar i { display: block; height: 100%; border-radius: 8px; background: var(--cyan); transition: width .3s ease; }
.read-bar.waiting i { width: 30%; animation: read-wait 1.4s ease-in-out infinite alternate; }
@keyframes read-wait {
  from { transform: translateX(0); }
  to { transform: translateX(233%); }
}
@media (prefers-reduced-motion: reduce) {
  .read-bar.waiting i { animation: none; }
}
.read-total { margin: 16px 0 0; font-size: 22px; font-weight: 600; color: var(--green); }
</style>
