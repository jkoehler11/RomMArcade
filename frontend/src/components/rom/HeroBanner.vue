<script setup lang="ts">
import { isTv } from '@/lib/tauri'
import { computed, ref, watch } from 'vue'
import { machineLabel, machineName } from '@/api/machine'
import type { Rom } from '@/api/types'
import { useRomActions } from '@/composables/useRomActions'
import { useStatusStore } from '@/composables/useStatus'
import { fmtBytes, installLabel } from '@/lib/format'
import { gameState, playBlocker, romRoute } from '@/lib/rom'
import AppIcon from '../ui/AppIcon.vue'
import PlatformNameIcon from '../ui/PlatformNameIcon.vue'

const props = defineProps<{ rom: Rom | null; localCount?: number; kicker?: string }>()
const actions = useRomActions()
const status = useStatusStore()

const state = computed(() => (props.rom ? gameState(props.rom) : null))
const blocker = computed(() => playBlocker(props.rom?.mapping))
const playHint = computed(() => {
  if (blocker.value === 'emulator') return 'This platform\'s emulator is not installed'
  if (blocker.value === 'core') return 'This platform\'s emulator is installed, but its core is not'
  return 'No launcher is mapped for this platform'
})
const playable = computed(() => status.emulationReady.value)
const busy = computed(() => (props.rom ? actions.isBusy(props.rom.id) : false))
// The phone banner's picture: the game's wide art (hero, fanart or a
// screenshot), or its cover when RomM has none of those.
const wideFailed = ref(false)
watch(() => props.rom?.id, () => { wideFailed.value = false })
const wideSrc = computed(() => {
  if (!props.rom) return ''
  if (!wideFailed.value) return `/api/hero/${props.rom.id}`
  return props.rom.cover ? `/api/cover/${props.rom.id}?size=large` : ''
})

function go(): void {
  if (!props.rom) return
  if (state.value?.installing || busy.value) return
  if (state.value?.installed) void actions.playRom(props.rom.id)
  else void actions.installRom(props.rom, { play: state.value?.canPlay })
}
</script>

<template>
  <section v-if="rom" class="hero" :data-rom="rom.id">
    <div v-if="rom.cover" class="hero-aura" aria-hidden="true">
      <img :src="`/api/cover/${rom.id}?size=large`" alt="" loading="eager">
    </div>
    <!-- The game's wide art behind the text, like RecompLauncher's home
         banner (arcade.css lays it out per screen size). -->
    <div v-if="wideSrc" class="hero-wide" aria-hidden="true">
      <img :src="wideSrc" alt="" loading="lazy" @error="wideFailed = true">
    </div>
    <div class="hero-art">
      <img v-if="rom.cover" :src="`/api/cover/${rom.id}?size=large`" alt="" loading="eager">
    </div>
    <div class="hero-body">
      <div class="hero-kicker">
        <span class="pulse" />{{ kicker || (state?.installed ? `Ready on ${machineLabel}` : 'Fresh from the library') }}
      </div>
      <h1 class="hero-title">{{ rom.name }}</h1>
      <div class="hero-meta">
        <span class="name-line">
          <PlatformNameIcon :slug="rom.platform_fs_slug || rom.platform_slug" :size="16" />
          <span>{{ rom.platform_name || rom.platform_fs_slug || 'RomM' }}</span>
        </span>
        <span v-if="rom.size">{{ fmtBytes(rom.size) }}</span>
        <span v-if="localCount"><b>{{ localCount }}</b> game{{ localCount === 1 ? '' : 's' }} ready on {{ machineName || (isTv() ? 'this TV' : 'this PC') }}</span>
      </div>
      <div class="hero-actions">
        <template v-if="playable">
          <button
            v-if="state?.installing"
            class="btn primary installing"
            type="button"
            disabled
          >
            <span class="spinner" /> {{ installLabel(state.job) }}
          </button>
          <button
            v-else
            class="btn primary"
            type="button"
            :disabled="busy || (state?.installed && !state?.canPlay)"
            :title="state?.installed && !state?.canPlay ? playHint : ''"
            @click="go"
          >
            <span v-if="busy" class="spinner" />
            <AppIcon v-else :name="state?.installed ? 'play' : 'download'" />
            {{ busy ? 'Syncing saves…' : state?.installed ? 'Play now' : state?.canPlay ? 'Install & play' : 'Install game' }}
          </button>
        </template>
        <RouterLink v-else class="btn primary" to="/emulators"><AppIcon name="settings" /> Turn on emulation</RouterLink>
        <RouterLink class="btn ghost" :to="romRoute(rom)">Details <AppIcon name="arrow" /></RouterLink>
      </div>
    </div>
  </section>
</template>
