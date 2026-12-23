<script setup lang="ts">
import { isTv } from '@/lib/tauri'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useConfirm } from 'primevue/useconfirm'
import { machineLabel, machineName } from '@/api/machine'
import type { Rom } from '@/api/types'
import { useGameMenu } from '@/composables/useGameMenu'
import { usePinnedGames } from '@/composables/usePinnedGames'
import { useRomActions } from '@/composables/useRomActions'
import { useRomWrites } from '@/composables/useRomWrites'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import { useUpdatesStore } from '@/composables/useUpdates'
import {
  gameActions,
  gamePageActions,
  type GameActionItem,
  type PendingEmulatorUpdate,
} from '@/lib/gameActions'
import AppIcon from '@/components/ui/AppIcon.vue'
import TroubleshootDialog from '@/components/game/TroubleshootDialog.vue'

/**
 * The window's one action menu.  Right-clicking a card or pressing the `...`
 * button on the game page opens this panel.  Both lists come from the
 * `gameActions()` registry (#266); the page's leaves out what it already shows.
 */
const menu = useGameMenu()
const router = useRouter()
const confirm = useConfirm()
const actions = useRomActions()
const writes = useRomWrites()
const pins = usePinnedGames()
const toasts = useToasts()
const status = useStatusStore()
const updates = useUpdatesStore()

const panel = ref<HTMLElement | null>(null)
const placed = ref(false)
const position = ref({ left: 0, top: 0 })
const troubleshootOpen = ref(false)
const troubleshootRom = ref<Rom | null>(null)

const open = computed(() => Boolean(menu.target.value))
const rom = computed<Rom | null>(() => menu.target.value?.rom || null)

const items = computed<GameActionItem[]>(() => {
  const target = rom.value
  if (!target) return []
  const prompt = actions.updatePrompt.value
  const update = prompt && Number(prompt.romId) === Number(target.id)
    ? (prompt.pending as PendingEmulatorUpdate)
    : null
  const list = menu.target.value?.onGamePage ? gamePageActions : gameActions
  return list(target, {
    busy: actions.isBusy(target.id),
    serverUrl: status.server.value.url || '',
    update,
    play: () => { void actions.playRom(target.id) },
    install: (play) => { void actions.installRom(target, { play }) },
    uninstall: () => { askUninstall(target) },
    toggleFavorite: () => { void writes.setFavorite(target, !target.favorite) },
    pinned: pins.isPinned(target.id),
    togglePin: () => {
      const next = pins.toggle(target)
      toasts.toast(
        next ? `${target.name} pinned to the sidebar` : `${target.name} unpinned from the sidebar`,
        'good',
        3500,
      )
    },
    togglePlayNext: () => { void writes.setPlayNext(target, !target.play_next) },
    go: (path) => { void router.push(path) },
    openInRomM: (url) => { window.open(url, '_blank', 'noopener,noreferrer') },
    updateEmulator: (pending) => { void runEmulatorUpdate(target, pending) },
    troubleshoot: () => {
      troubleshootRom.value = target
      troubleshootOpen.value = true
    },
    resetPlaytime: () => { askResetPlaytime(target) },
    hasPlaytime: Boolean(target.has_playtime),
  })
})

function askResetPlaytime(target: Rom): void {
  confirm.require({
    message: `Its play time and sessions on ${machineName.value || (isTv() ? 'this TV' : 'this computer')} go back to zero.`,
    header: `Reset play time for ${target.name}?`,
    icon: 'pi pi-history',
    acceptLabel: 'Reset Play Time',
    rejectLabel: 'Keep it',
    accept: async () => {
      const ok = await actions.resetPlaytime(target.id)
      if (ok) toasts.toast(`${target.name}'s play time is reset.`, 'good', 3500)
    },
  })
}

function askUninstall(target: Rom): void {
  confirm.require({
    message: `This removes the installed game from ${machineLabel.value}'s game folder. It cannot be undone from RomMArcade.`,
    header: `Uninstall ${target.name}?`,
    icon: 'pi pi-exclamation-triangle',
    acceptLabel: 'Uninstall',
    rejectLabel: 'Cancel',
    acceptClass: 'p-button-danger',
    accept: async () => {
      await actions.uninstall(target.id, true)
    },
  })
}

async function runEmulatorUpdate(target: Rom, pending: PendingEmulatorUpdate): Promise<void> {
  const emulator = String(pending.emulator || '')
  if (!emulator) return
  await updates.startEmulatorUpdate(emulator, String(pending.app_id || ''))
  actions.updatePrompt.value = null
  void actions.playRom(target.id)
}

function place(): void {
  const target = menu.target.value
  const element = panel.value
  if (!target || !element) return
  const rect = element.getBoundingClientRect()
  const pad = 8
  const wantedLeft = target.align === 'right' ? target.x - rect.width : target.x
  const left = Math.min(Math.max(pad, wantedLeft), Math.max(pad, window.innerWidth - rect.width - pad))
  let top = target.y
  // The page keeps clear of a phone's status and gesture bars with the body's
  // padding; a fixed menu has to do so itself.
  const bars = getComputedStyle(document.body)
  const first = pad + (Number.parseFloat(bars.paddingTop) || 0)
  const last = window.innerHeight - pad - (Number.parseFloat(bars.paddingBottom) || 0)
  if (top + rect.height > last) top = target.y - rect.height
  top = Math.min(Math.max(first, top), Math.max(first, last - rect.height))
  position.value = { left, top }
}

function closeMenu(restoreFocus: boolean): void {
  const current = menu.target.value
  menu.close()
  if (restoreFocus && current?.opener?.isConnected) current.opener.focus()
}

function select(item: GameActionItem): void {
  if (item.disabled) return
  const restore = Boolean(menu.target.value?.restoreFocus)
  closeMenu(restore)
  item.run()
}

function onPanelKey(event: KeyboardEvent): void {
  const buttons = [...(panel.value?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]:not([disabled])') || [])]
  if (!buttons.length) return
  const current = buttons.indexOf(document.activeElement as HTMLButtonElement)
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    buttons[(current + 1) % buttons.length]!.focus()
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    buttons[(current - 1 + buttons.length) % buttons.length]!.focus()
  } else if (event.key === 'Home') {
    event.preventDefault()
    buttons[0]!.focus()
  } else if (event.key === 'End') {
    event.preventDefault()
    buttons[buttons.length - 1]!.focus()
  } else if (event.key === 'Tab') {
    closeMenu(false)
  }
}

function onPointerDown(event: PointerEvent): void {
  if (!menu.target.value) return
  if (panel.value && event.target instanceof Node && panel.value.contains(event.target)) return
  closeMenu(false)
}

function onDocumentKey(event: KeyboardEvent): void {
  if (!menu.target.value) return
  if (event.key !== 'Escape') return
  event.preventDefault()
  event.stopPropagation()
  closeMenu(Boolean(menu.target.value.restoreFocus))
}

function onViewportChange(): void {
  if (menu.target.value) closeMenu(false)
}

watch(open, async (isOpen) => {
  if (!isOpen) {
    placed.value = false
    return
  }
  placed.value = false
  await nextTick()
  place()
  placed.value = true
  await nextTick()
  panel.value?.querySelector<HTMLButtonElement>('[role="menuitem"]:not([disabled])')?.focus()
})

onMounted(() => {
  document.addEventListener('pointerdown', onPointerDown, true)
  document.addEventListener('keydown', onDocumentKey, true)
  window.addEventListener('resize', onViewportChange)
  window.addEventListener('scroll', onViewportChange, true)
})
onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', onPointerDown, true)
  document.removeEventListener('keydown', onDocumentKey, true)
  window.removeEventListener('resize', onViewportChange)
  window.removeEventListener('scroll', onViewportChange, true)
})
</script>

<template>
  <Teleport to="body">
    <div
      v-if="open && rom"
      ref="panel"
      class="game-menu"
      :class="{ placed }"
      role="menu"
      :aria-label="`Actions for ${rom.name}`"
      :style="{ left: `${position.left}px`, top: `${position.top}px` }"
      @keydown="onPanelKey"
    >
      <template v-for="item in items" :key="item.id">
        <div v-if="item.divider" class="game-menu-sep" role="separator" />
        <button
          class="game-menu-item"
          :class="{ danger: item.tone === 'danger' }"
          type="button"
          role="menuitem"
          :disabled="item.disabled"
          :aria-disabled="item.disabled || undefined"
          @click="select(item)"
        >
          <AppIcon :name="item.icon" :size="15" />
          <span class="game-menu-label">{{ item.label }}</span>
          <span v-if="item.hint" class="game-menu-hint">{{ item.hint }}</span>
        </button>
      </template>
    </div>
  </Teleport>
  <TroubleshootDialog v-model:visible="troubleshootOpen" :rom="troubleshootRom" />
</template>
