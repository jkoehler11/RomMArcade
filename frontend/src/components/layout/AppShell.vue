<script setup lang="ts">
/**
 * The window's frame: a sidebar of destinations, a header for status and
 * search, and the view in the remaining space.
 *
 * Layout only — the entries are the routes that already exist, and no view
 * changes because it sits inside this.  A cabinet has no sidebar, so `kiosk`
 * renders nothing at all rather than a narrow variant: the kiosk keeps its own
 * layout, and mounting this by accident must not put a nav on a cabinet.
 *
 * Below 700 px wide or 500 px tall the sidebar becomes a drawer with its own close control, its
 * own tab order and its own scroll lock.  The drawer closes on four things —
 * its ✕, Esc, a scrim click and a route change — because the fourth is the one
 * that leaves a panel open over the page it just navigated to.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch, watchEffect } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { useEventListener, useElementSize } from '@vueuse/core'
import { useKept } from '@/lib/kept'
// The icon the app is installed with, so that there is only one.
import appIcon from '../../../../src-tauri/icons/128x128.png'
import AppIcon from '@/components/ui/AppIcon.vue'
import type { IconName } from '@/components/ui/icons'
import { useStatusStore } from '@/composables/useStatus'
import { registerEscape } from '@/composables/useEscapeStack'
import { statusFor } from '@/lib/searchCopy'
import WindowControls from '@/components/layout/WindowControls.vue'
import AccountSwitcher from '@/components/layout/AccountSwitcher.vue'
import MachinePicker from '@/components/layout/MachinePicker.vue'
import { useArcades } from '@/composables/useArcades'
import TauriResizeEdges from '@/components/layout/TauriResizeEdges.vue'
import { isAndroidShell, isPhone, isTauri } from '@/lib/tauri'
import { scrollPageByKey, setPageScroller } from '@/lib/pageScroll'
import { artUnderBar } from '@/lib/heroBar'

export interface NavItem {
  key: string
  label: string
  to: string
  /** Small count pill on the right, e.g. active transfers on Activities. */
  badge?: number
  badgeTitle?: string
}

/** One line glyph per destination: a sidebar item is an icon and a name. */
const NAV_ICONS: Record<string, IconName> = {
  home: 'home',
  library: 'grid',
  platforms: 'cart',
  installed: 'check',
  activities: 'download',
  updates: 'refresh',
  collections: 'folder',
  jukebox: 'music',
  emulators: 'chip',
  achievements: 'trophy',
}
function iconFor(key: string): IconName {
  return NAV_ICONS[key] || 'grid'
}

const props = withDefaults(defineProps<{
  items: NavItem[]
  active: string
  kiosk?: boolean
}>(), { kiosk: false })

const route = useRoute()
const emit = defineEmits<{ search: [] }>()
const status = useStatusStore()

// The page region is a focus target, not a tab stop: `tabindex="-1"` lets the
// shell move focus here when something above the page unmounts under the
// person's hands (#343), and keeps it out of the Tab order everywhere else.
const viewEl = ref<HTMLElement | null>(null)
// Over a page's banner art (a phone's home, any game page) the bar lies
// clear until the art has scrolled away, then solid again.
const overArt = computed(() => artUnderBar.value)
const pastArt = ref(false)
// Over the art the bar covers the top of the page, so what sticks there has to
// stick below it (--bar-h).
const barEl = ref<HTMLElement | null>(null)
const { height: barHeight } = useElementSize(barEl, undefined, { box: 'border-box' })
useEventListener(viewEl, 'scroll', () => { pastArt.value = (viewEl.value?.scrollTop ?? 0) > Math.min(380, window.innerHeight * 0.4) }, { passive: true })
watchEffect(() => setPageScroller(viewEl.value), { flush: 'post' })
useEventListener(document, 'keydown', scrollPageByKey)
defineExpose({ focusView: () => viewEl.value?.focus({ preventScroll: true }) })

const drawer = ref(false)
const wide = ref(true)
let opener: HTMLElement | null = null
let dropEscape: (() => void) | null = null

const connected = computed(() => Boolean(status.server.value?.reachable))
// The footer's only source is the table's `status` column: a boolean cannot
// say "Connected, with errors" (a 500) or "Signed out" (a refused token), and
// this line follows a person between every screen (#251, qa).
const statusLabel = computed(() => statusFor(status.server.value?.cause)
  || (connected.value ? 'Connected' : 'Not connected'))
const statusDetail = computed(() => {
  if (connected.value) return status.server.value?.name || status.server.value?.url || ''
  return status.server.value?.error || 'The RomM server did not answer.'
})
// Settings is pinned to the foot of the sidebar (the launcher places it there),
// with setup still counting as the same destination while someone is on it.
const settingsActive = computed(() => route.path.startsWith('/settings') || route.path === '/setup')

// The desktop strip is drawn by App.vue when the shell created a frameless
// window; the sidebar's brand row gives way to it.  The Tauri shell (Phase 0
// of #264) always creates a frameless window and owns its own controls.
const tauriShell = isTauri() && !isAndroidShell()
// A phone links arcades (#626): the picker in the header and "Scan a machine"
// in the drawer.  A phone that chose an arcade last time opens on it.
const phone = isPhone()
const router = useRouter()
const machines = useArcades()
onMounted(async () => {
  if (!phone) return
  await machines.load()
  if (machines.current.value && route.path === '/') {
    await router.replace(`/arcade/${encodeURIComponent(machines.current.value.id)}`)
  }
})
const frameless = computed(() => tauriShell || status.windowPreview.value || Boolean(status.status.value?.window?.frameless))
// Normal mode hides the titlebar controls while the window is fullscreen
// (#532); Big Picture never mounts this shell with a nav, so it has none.
const fullscreen = computed(() => Boolean(status.fullscreen?.value))
const movable = computed(() => tauriShell || Boolean(status.status.value?.window?.movable))
const controls = computed(() => tauriShell || Boolean(status.status.value?.window?.controls))
// Hiding the focused control would drop focus to <body>; move it to the page,
// and when the controls come back with focus on the body, land on the page
// region rather than leaving the next Tab at the top of the document.
watch(fullscreen, (on) => {
  if (typeof document === 'undefined') return
  const active = document.activeElement
  if (on) {
    if (active instanceof HTMLElement && active.closest('.window-controls')) {
      viewEl.value?.focus({ preventScroll: true })
    }
  } else if (active === document.body) {
    viewEl.value?.focus({ preventScroll: true })
  }
})
// The topbar is the drag band when frameless; the controls component owns the
// capability guard, so the bar asks it rather than calling the shell itself.
const chrome = ref<InstanceType<typeof WindowControls> | null>(null)
function onBarPointerDown(event: PointerEvent): void {
  if (!frameless.value) return
  chrome.value?.dragFrom(event)
}
function onBarDoubleClick(event: MouseEvent): void {
  if (!frameless.value) return
  chrome.value?.maximizeFrom(event)
}

// Short counts as narrow: a phone on its side is wide enough for the sidebar
// but shows half its destinations, so it gets the drawer too.  The same
// condition is written out in this file's styles.
const media = window.matchMedia('(min-width: 700px) and (min-height: 500px)')
const onMedia = (event: MediaQueryListEvent): void => {
  wide.value = event.matches
  if (wide.value) closeDrawer(false)
}
wide.value = media.matches
media.addEventListener('change', onMedia)

// The desktop rail folds to icons only and remembers that choice.  A phone
// keeps the full drawer labels even if the rail was folded on the desktop:
// the drawer opens rarely, and only getting icons would make it a guessing game.
const collapsed = useKept<boolean>('rommarcade.sidebar.collapsed', false)
const rail = computed(() => collapsed.value && wide.value)
function toggleCollapsed(): void {
  collapsed.value = !collapsed.value
}
function linkTitle(item: NavItem): string | undefined {
  if (!rail.value) return undefined
  if (item.badgeTitle) return `${item.label} · ${item.badgeTitle}`
  if (item.badge) return `${item.label} · ${item.badge}`
  return item.label
}

function openDrawer(event: Event): void {
  opener = (event.currentTarget as HTMLElement) ?? null
  drawer.value = true
  // The drawer is a layer; a modal opened over it registers above and takes
  // Escape first, so closing the modal cannot close the drawer (#247).
  dropEscape = registerEscape(() => closeDrawer())
  void nextTick(() => {
    (document.querySelector('.shell .drawer-close') as HTMLElement | null)?.focus()
  })
}

function closeDrawer(restore = true): void {
  if (!drawer.value) return
  drawer.value = false
  dropEscape?.()
  dropEscape = null
  if (restore) opener?.focus({ preventScroll: true })
}

function toggleDrawer(event?: Event): void {
  if (drawer.value) closeDrawer()
  else openDrawer(event ?? new Event('drawer'))
}


// The fourth way out: navigating from the drawer must not leave it open over
// the page it navigated to.
watch(() => route.fullPath, () => closeDrawer(false))

onBeforeUnmount(() => {
  dropEscape?.()
  media.removeEventListener('change', onMedia)
  setPageScroller(null)
})
</script>

<template>
  <div v-if="!props.kiosk" class="app-frame">
    <TauriResizeEdges />
    <div class="shell">
    <div
      v-if="drawer && !wide"
      class="scrim"
      @click="closeDrawer()"
    />
    <!-- inert, not aria-hidden: the shut drawer is off-screen but still laid
         out, so hidden-with-focusable-children is the markup actively lying.
         One attribute removes it from the tab order and the a11y tree. -->
    <aside class="sidebar" :class="{ open: drawer, collapsed: rail }" :inert="!wide && !drawer ? true : undefined">
      <!-- The rail owns the brand in every width, level with the window
           controls (RecompLaunches arrangement; no separate strip). -->
      <RouterLink class="brand" to="/" aria-label="RomMArcade library">
        <img class="brand-glyph" :src="appIcon" alt="">
        <span class="brand-text"><b>RomM</b><em>Arcade</em></span>
      </RouterLink>
      <button
        v-if="!wide"
        type="button"
        class="drawer-close"
        aria-label="Close navigation"
        @click="closeDrawer()"
      >✕</button>
      <nav class="side-nav" aria-label="Main">
        <RouterLink
          v-for="item in props.items"
          :key="item.key"
          :to="item.to"
          :class="{ active: props.active === item.key }"
          :aria-current="props.active === item.key ? 'page' : undefined"
          :title="linkTitle(item)"
          :aria-label="rail ? linkTitle(item) : undefined"
        >
          <AppIcon :name="iconFor(item.key)" :size="16" />
          <span class="nav-label">{{ item.label }}</span>
          <span
            v-if="item.badge"
            class="nav-count"
            :title="item.badgeTitle || `${item.badge} active`"
          >{{ item.badge > 99 ? '99+' : item.badge }}</span>
        </RouterLink>
      </nav>
      <slot name="pinned" />
      <nav class="side-util" aria-label="Workspace">
        <RouterLink
          v-if="phone"
          to="/link"
          :class="{ active: route.path === '/link' }"
          data-test="scan-arcade"
        >
          <AppIcon name="bigpicture" :size="16" />
          <span class="nav-label">Scan a machine</span>
        </RouterLink>
        <a
          class="side-bigpicture"
          href="/bigpicture?free=1"
          :title="rail ? 'Big Picture' : undefined"
          :aria-label="rail ? 'Big Picture' : undefined"
        >
          <AppIcon name="bigpicture" :size="16" />
          <span class="nav-label">Big Picture</span>
        </a>
        <AccountSwitcher v-if="!isAndroidShell()" :rail="rail" />
        <RouterLink
          to="/settings"
          :class="{ active: settingsActive }"
          :aria-current="settingsActive ? 'page' : undefined"
          :title="rail ? 'Settings' : undefined"
          :aria-label="rail ? 'Settings' : undefined"
        >
          <AppIcon name="settings" :size="16" />
          <span class="nav-label">Settings</span>
        </RouterLink>
        <button
          v-if="wide"
          class="side-collapse"
          type="button"
          :aria-label="rail ? 'Expand navigation' : 'Collapse navigation'"
          :aria-expanded="!rail"
          :title="rail ? 'Expand navigation' : 'Collapse navigation'"
          @click="toggleCollapsed"
        >
          <AppIcon :name="rail ? 'expand' : 'collapse'" :size="16" />
          <span class="nav-label">{{ rail ? 'Expand' : 'Collapse' }}</span>
        </button>
      </nav>
      <p class="side-status" :class="{ bad: !connected }" :title="statusDetail">
        <i aria-hidden="true" />
        <span class="nav-label">{{ statusLabel }}</span>
      </p>
    </aside>

    <div class="pane" :class="{ 'over-art': overArt }" :style="{ '--bar-h': overArt ? `${barHeight}px` : '0px' }">
      <header
        ref="barEl"
        class="topbar"
        :class="{ frameless, 'past-art': overArt && pastArt }"
        :data-drag-region="frameless ? '' : undefined"
        @pointerdown="onBarPointerDown"
        @dblclick="onBarDoubleClick"
      >
        <button
          v-if="!wide"
          type="button"
          class="menu-btn"
          data-no-drag
          aria-label="Open navigation"
          :aria-expanded="drawer"
          @click="toggleDrawer"
        >
          ☰
        </button>
        <!-- At 360 a text field is a caret with nowhere to put a result: the
             header carries a trigger that opens the same modal as the chord. -->
        <button
          v-if="!wide"
          type="button"
          class="search-trigger"
          aria-label="Search"
          @click="emit('search')"
        >
          <AppIcon name="search" :size="16" />
        </button>
        <MachinePicker v-if="phone" />
        <slot name="header" />
        <WindowControls
          v-if="frameless && !fullscreen"
          ref="chrome"
          :movable="movable"
          :preview="status.windowPreview.value"
          :controls="controls"
        />
      </header>
      <!-- While the drawer is open the page behind it is not operable: the
           lock stops the wheel, inert stops Tab. -->
      <main ref="viewEl" class="page-scroll" :class="{ locked: drawer && !wide }" tabindex="-1" :inert="drawer && !wide ? true : undefined">
        <!-- The column's width and padding are its own: on the scroller they
             would put the scrollbar mid-window and offset every pinned row. -->
        <div class="view">
          <slot />
        </div>
      </main>
    </div>
    </div>
  </div>
</template>

<style scoped>
/* The shell is exactly the window, and only the page inside it scrolls.  The
   bar and the sidebar stay put because nothing moves them: pinning them over a
   scrolling window made them jump on Linux (see lib/pageScroll). */
.shell { display: flex; height: var(--app-height); overflow: hidden; }
.sidebar {
  flex: 0 0 236px; display: flex; flex-direction: column; gap: 1rem;
  padding: 1.25rem 1rem; border-right: 1px solid var(--line);
  background: var(--panel); min-width: 0;
  /* The nav is a rail of its own beside the page, so the destination list and
     the status footer never drift off the bottom of a long catalogue.  The
     sidebar itself never scrolls; the Pinned list scrolls inside its own
     section when it outgrows the rail. */
  overflow: hidden;
}
/* In a window too short for every destination the list scrolls; Settings and
   the server's state stay on screen below it. */
.side-nav {
  flex: 0 1 auto; min-height: 0; overflow: hidden auto; scrollbar-width: none;
  display: flex; flex-direction: column; gap: .25rem;
}
.side-nav::-webkit-scrollbar { display: none; }
.side-nav a { flex: none; }
.side-nav a, .side-util a, .side-util button {
  display: flex; align-items: center; gap: .6rem;
  padding: .55rem .75rem; border-radius: 8px; text-decoration: none;
  color: var(--muted); font-size: .875rem; font-weight: 600;
  transition: color .15s, background .15s;
}
.side-util button {
  width: 100%; border: 0; background: none; font: inherit; font-size: .875rem;
  font-weight: 600; cursor: pointer; text-align: left;
}
.side-nav :deep(.icon), .side-util :deep(.icon) { width: 16px; height: 16px; flex: none; }
.side-nav .nav-label, .side-util .nav-label { flex: 1 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.side-nav .nav-count {
  flex: none; min-width: 18px; height: 18px; padding: 0 5px; display: inline-flex;
  align-items: center; justify-content: center; border-radius: 9px;
  background: var(--cyan); color: var(--on-accent);
  font-family: var(--mono); font-size: 11px; font-weight: 700; line-height: 1;
}
.side-nav a.active .nav-count { background: var(--cyan); color: var(--on-accent); }
/* One accent per screen: the row you are on is the tinted one, in the accent
   colour, and everything else is quiet until hovered. */
.side-nav a:hover, .side-util a:hover, .side-util button:hover { color: var(--text); background: color-mix(in srgb, var(--text) 5%, transparent); }
.side-nav a.active, .side-util a.active { color: var(--cyan); background: color-mix(in srgb, var(--cyan) 12%, transparent); }
.side-util {
  flex: none; margin-top: auto; padding-top: .75rem; border-top: 1px solid var(--line);
  display: flex; flex-direction: column; gap: .25rem;
}
.side-status {
  display: flex; align-items: center; gap: .5rem; padding: 0 .75rem;
  font-size: .75rem; color: var(--muted);
}
.side-status i { width: 8px; height: 8px; border-radius: 50%; background: var(--green); }
.side-status.bad i { background: var(--red); }
.pane { flex: 1 1 auto; display: flex; flex-direction: column; min-width: 0; position: relative; }
.pane.over-art .topbar {
  position: absolute; top: 0; left: 0; right: 0; z-index: 30;
  background: transparent; border-bottom-color: transparent; transition: background .2s, border-color .2s;
  -webkit-backdrop-filter: none; backdrop-filter: none;
}
.pane.over-art .topbar.past-art { background: var(--bg); border-bottom-color: var(--line); }
.pane.over-art .topbar :is(.menu-btn, .search-trigger) {
  background: color-mix(in srgb, var(--bg) 45%, transparent); border-color: color-mix(in srgb, var(--text) 16%, transparent);
  -webkit-backdrop-filter: blur(10px); backdrop-filter: blur(10px);
}
/* A column flex item's default min-width is its content's min-content width, so
   without this the view is as wide as the widest thing inside it and the page
   scrolls sideways.  The pre-shell layout was a block and shrank; this keeps
   that behaviour rather than teaching every view a new rule. */
.view { width: 100%; min-width: 0; }
/* Always a scrollbar's width, so columns do not move when a page outgrows the
   window (WebKitGTK has no scrollbar-gutter). */
.page-scroll { flex: 1 1 auto; min-width: 0; min-height: 0; overflow: hidden scroll; container-type: inline-size; }
.page-scroll.locked { overflow: hidden; }
/* Programmatic focus only: a ring around the whole page reads as a broken
   layout, and the landmark's own name is what announces the move. */
.page-scroll:focus { outline: none; }
.topbar { position: relative; flex: none; display: flex; align-items: center; gap: .75rem; padding: .75rem 1rem; border-bottom: 1px solid var(--line); }
.search-trigger { width: 44px; height: 34px; border-radius: 6px; border: 1px solid var(--line); background: transparent; color: inherit; cursor: pointer; display: grid; place-items: center; }
@media (max-width: 699px), (max-height: 499px) {
  /* The field gives way to the trigger; one search control, not two. */
  .topbar :deep(.searchbox) { display: none; }
}
/* Frameless: the topbar itself is the 44 px band at the very top — rail brand
   on the left, controls at the top right, drag region across the background.
   It sits above the page rather than over it. */
.topbar.frameless {
  z-index: 30;
  height: 44px; padding: 4px 8px 4px var(--view-x); gap: .5rem; flex-wrap: nowrap;
  background: var(--bg); backdrop-filter: none;
  border-bottom: 1px solid var(--line);
  -webkit-app-region: drag; cursor: default; user-select: none;
}
.topbar.frameless :is(a, button, input, textarea, .searchbox, .search-trigger) { -webkit-app-region: no-drag; }
/* Drag regions also hide text selection: the search field must stay selectable. */
.topbar.frameless :is(input, textarea) { user-select: text; -webkit-user-select: text; }
.topbar.frameless .searchbox { flex: 1 1 auto; min-width: 0; }
.topbar.frameless > :not(.searchbox) { flex: none; }
/* The sidebar rail keeps its wordmark at every desktop width: the reference
   has the brand in the rail, and the global 1280px rule hid it there too. */
.sidebar .brand-text { display: flex; }
.menu-btn { width: 36px; height: 36px; border-radius: 6px; border: 1px solid var(--line); background: transparent; color: inherit; cursor: pointer; }
/* A finger needs more than a pointer does; the bar gives up its padding, not
   the page its height. */
@media (pointer: coarse) {
  .topbar:not(.frameless) { padding-block: .4rem; }
  .menu-btn, .search-trigger { width: 44px; height: 44px; }
}
.scrim { position: fixed; inset: 0; background: rgb(0 0 0 / .55); z-index: 40; }

@media (max-width: 699px), (max-height: 499px) {
  .sidebar {
    /* Between a phone's status and gesture bars, like the page itself. */
    position: fixed; inset: env(safe-area-inset-top) auto env(safe-area-inset-bottom) env(safe-area-inset-left);
    width: min(272px, 84vw); z-index: 50;
    /* All the way out, past the camera cutout's inset on a phone's side. */
    transform: translateX(calc(-100% - env(safe-area-inset-left))); transition: transform .18s ease;
  }
  .sidebar.open { transform: none; }
  .drawer-close {
    position: absolute; top: .75rem; right: .75rem; width: 36px; height: 36px;
    border-radius: 6px; border: 1px solid var(--line); background: transparent;
    color: inherit; cursor: pointer;
  }
}
@media (min-width: 700px) and (max-width: 1023px) {
  .sidebar { flex-basis: 212px; }
}

/* The smallest window (640 px tall) still shows the whole sidebar. */
@media (max-height: 760px) {
  .sidebar { gap: .6rem; padding-block: .8rem; }
  .side-nav, .side-util { gap: .1rem; }
  .side-nav a, .side-util a, .side-util button { padding-block: .4rem; }
  .side-util { padding-top: .5rem; }
}

/* The folded rail: icons only, labels hidden, badges tucked onto the icon's
   corner, tooltips naming each destination.  Kept between starts and
   applied only while wide, so the mobile drawer keeps its labels. */
.sidebar.collapsed { flex-basis: 68px; padding: 1.25rem .55rem; }
.sidebar.collapsed .brand { justify-content: center; }
.sidebar.collapsed .brand-text { display: none; }
.sidebar.collapsed .side-nav a,
.sidebar.collapsed .side-util a,
.sidebar.collapsed .side-util button {
  justify-content: center; gap: 0; padding: .6rem .45rem;
}
.sidebar.collapsed .nav-label { display: none; }
.sidebar.collapsed .side-nav a { position: relative; }
.sidebar.collapsed .side-nav .nav-count {
  position: absolute; top: 2px; right: 2px; min-width: 14px; height: 14px;
  padding: 0 3px; border-radius: 7px; font-size: 9px;
}
.sidebar.collapsed :deep(.side-pinned) { display: none; }
.sidebar.collapsed .side-status { justify-content: center; padding: 0; }
.sidebar.collapsed .side-collapse { color: var(--cyan); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--cyan) 45%, transparent); }
</style>
