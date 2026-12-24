/**
 * #335: the page must render on every launch, not only on the one that draws a
 * changelog card or an update banner.
 *
 * 0.20.6 and 0.20.7 put `WhatsNewCard` between the fatal `EmptyState` and the
 * `RouterView`, so the router took the card's `v-else`: with nothing to
 * announce — the normal state of every launch after the first — the card
 * rendered a comment and took the whole page with it.  The sidebar painted, the
 * view stayed empty, and `/api/roms` was never requested.
 *
 * These rows assert the rendered route node inside `.view`, not the card's own
 * flag: the card was behaving the whole time, the page was missing.  A test on
 * the flag passes on the broken tree.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick, ref } from 'vue'
import { mount } from '@vue/test-utils'
import { createRouter, createWebHashHistory } from 'vue-router'
import { VueQueryPlugin } from '@tanstack/vue-query'
import { createQueryClient } from '@/api/queryClient'

// The status payload is the input under test, so it is the one thing not
// mocked away: every mount reads it, and its `previous_version` decides whether
// the changelog card draws.
const state = vi.hoisted(() => ({
  status: null as unknown as { value: Record<string, unknown> | null },
  fatal: null as unknown as { value: string },
}))

// AppShell reads `server` and `windowPreview`; App reads `ready`, `fatal`,
// `kioskCabinet`, `configured` and `update.available`.  Stub every field the
// mount touches, not the ones the assertion mentions.
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: state.status,
    config: ref({}),
    server: ref({ reachable: true, name: 'Mock RomM', cause: 'ok' }),
    ready: ref(true),
    fatal: state.fatal,
    kioskCabinet: ref(false),
    windowPreview: ref(false),
    load: async () => {},
    applyDisplayMode: () => {},
    refreshStatus: async () => {},
  }),
}))
vi.mock('@/composables/useDownloads', () => ({
  useDownloadsStore: () => ({ jobs: ref([]), start: () => {}, pollPulse: async () => {} }),
}))
vi.mock('@/composables/useRomActions', () => ({
  useRomActions: () => ({ playError: ref(null), playRom: async () => {}, installRom: async () => {} }),
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: () => {} }) }))
vi.mock('@/composables/useUploads', () => ({
  useUploadsStore: () => ({ items: ref([]) }),
}))
vi.mock('@/composables/useUpdates', () => ({
  useUpdatesStore: () => ({
    classes: ref({}),
    check: async () => {},
    loadEmulatorUpdates: async () => {},
    availableCount: ref(0),
    badgeTitle: ref(''),
  }),
}))
vi.mock('@/api/client', () => ({
  ApiError: class ApiError extends Error {},
  api: {
    libraryRefresh: async () => ({}),
    windowFullscreen: async () => ({ supported: true }),
  },
}))

import App from '@/App.vue'

/**
 * The real `AppShell` and the real `RouterView`: `.view` and the route's node
 * are the subject, so neither may be stubbed.  Everything else in the frame is
 * noise for this question and is stubbed to keep the mount cheap.
 */
const DialogStub = {
  name: 'Dialog',
  inheritAttrs: false,
  props: ['visible', 'header', 'modal'],
  emits: ['update:visible', 'after-hide'],
  watch: { visible(this: { $emit: (name: string) => void }, now: boolean) { if (!now) this.$emit('after-hide') } },
  template: '<div v-if="visible" class="whats-new"><slot /><slot name="footer" /></div>',
}

async function mountApp() {
  const router = createRouter({
    history: createWebHashHistory(),
    routes: [{ path: '/', name: 'library', component: { template: '<div class="route-page">library</div>' } }],
  })
  // The first navigation resolves asynchronously; a `RouterView` mounted before
  // it settles renders nothing, which would make every row here pass for the
  // wrong reason on a fixed tree and fail for the wrong one on the broken tree.
  await router.push('/')
  await router.isReady()
  const wrapper = mount(App, {
    // Attached on purpose: a detached tree's `focus()` is a no-op in jsdom, so a
    // focus row there passes for a reason nobody would accept as proof.
    attachTo: document.body,
    global: {
      plugins: [router, [VueQueryPlugin, { queryClient: createQueryClient() }] as unknown as never],
      stubs: {
        UpdateAnnouncementModal: true,
        Dialog: DialogStub,
        SearchBox: true,
        DownloadTray: true,
        ToastStack: true,
        PlayerBar: true,
        SearchModal: true,
        ConfirmDialog: true,
        GameActionMenu: true, SaveOwnerPrompt: true,
      },
    },
  })
  mounted.push(wrapper)
  return wrapper
}

/**
 * A mounted shell keeps its watchers and its `document` listeners alive, so an
 * unmounted wrapper answers the next row's click.  Every mount is tracked and
 * torn down between rows.
 */
const mounted: Array<{ unmount: () => void }> = []

afterEach(() => {
  while (mounted.length) mounted.pop()?.unmount()
})

function baseStatus(overrides: Record<string, unknown> = {}) {
  return {
    version: '0.20.8',
    previous_version: '0.20.8',
    configured: true,
    update: { available: false },
    lock: { enabled: false },
    ...overrides,
  }
}

beforeEach(() => {
  localStorage.clear()
  state.status = ref(baseStatus())
  state.fatal = ref('')
})

describe('the page renders whatever else the launch draws', () => {
  it('renders the route on a repeat launch of the same version', async () => {
    // The failing state of 0.20.6/0.20.7: same version as last launch, no
    // update, so the card has nothing to say.
    const wrapper = await mountApp()
    await wrapper.vm.$nextTick()
    await wrapper.vm.$nextTick()

    expect(wrapper.get('.view').find('.route-page').exists()).toBe(true)
    expect(wrapper.find('.whats-new').exists()).toBe(false)
  })

  it('renders the route when an update is available', async () => {
    state.status = ref(baseStatus({ update: { available: true, version: '0.21.0' } }))
    const wrapper = await mountApp()
    await wrapper.vm.$nextTick()
    await wrapper.vm.$nextTick()

    expect(wrapper.get('.view').find('.route-page').exists()).toBe(true)
  })

  it('renders the route underneath the changelog on a version crossing', async () => {
    state.status = ref(baseStatus({ version: '0.20.6', previous_version: '0.20.5' }))
    const wrapper = await mountApp()
    await wrapper.vm.$nextTick()
    await wrapper.vm.$nextTick()

    // Over the page, not in it.
    expect(wrapper.find('.whats-new').exists()).toBe(true)
    expect(wrapper.get('.view').find('.whats-new').exists()).toBe(false)
    expect(wrapper.get('.view').find('.route-page').exists()).toBe(true)
  })

  it('renders the route when the service is not answering', async () => {
    // `fatal` used to be chained to the page the same way; an apology drawn
    // over the view must not be the only thing in it.
    state.status = ref(baseStatus({ version: '', previous_version: '' }))
    state.fatal = ref('The RomMArcade service is not answering.')
    const wrapper = await mountApp()
    await wrapper.vm.$nextTick()
    await wrapper.vm.$nextTick()

    expect(wrapper.get('.view').text()).toContain("RomMArcade can't start")
    expect(wrapper.get('.view').find('.route-page').exists()).toBe(true)
  })
})

describe('dismissing the card leaves the person somewhere', () => {
  // #343: clicking `Got it` unmounts the `<section>` that holds the focused
  // button, so focus fell to `<body>` and the next Tab started at the top of the
  // document — on the one launch where the layout moved under them and the card
  // is the thing explaining why.
  const crossing = () => ref(baseStatus({ version: '0.20.6', previous_version: '0.20.5' }))

  it('moves focus to the page when the card is dismissed', async () => {
    state.status = crossing()
    const wrapper = await mountApp()
    await nextTick()
    await nextTick()

    const card = wrapper.get('.whats-new')
    await card.get('button').trigger('click')
    await nextTick()
    await nextTick()

    expect(wrapper.find('.whats-new').exists()).toBe(false)
    expect(document.activeElement).not.toBe(document.body)
    expect(document.activeElement).toBe(wrapper.get('.page-scroll').element)
    // The page is still there after the card goes: the dismissal is a removal
    // of one child, not a toggle of the route.
    expect(wrapper.get('.view').find('.route-page').exists()).toBe(true)
  })

  it('stays open when an update is found while it is being read', async () => {
    state.status = crossing()
    const wrapper = await mountApp()
    await nextTick()
    state.status.value = { ...state.status.value, update: { available: true } }
    await nextTick()
    await nextTick()
    expect(wrapper.find('.whats-new').exists()).toBe(true)
  })

  it('leaves focus alone on a launch with no card', async () => {
    state.status = ref(baseStatus())
    const wrapper = await mountApp()
    await nextTick()
    await nextTick()

    expect(wrapper.find('.whats-new').exists()).toBe(false)
    expect(document.activeElement).toBe(document.body)
  })

  it('stays dismissed for that version across a reload', async () => {
    state.status = crossing()
    const first = await mountApp()
    await nextTick()
    await nextTick()
    await first.get('.whats-new button').trigger('click')
    await nextTick()
    await nextTick()

    expect(localStorage.getItem('rommarcade.whatsNew.dismissed')).toBe('0.20.6')
    // A reloaded window mounts a fresh App over the same localStorage.
    const reloaded = await mountApp()
    await nextTick()
    await nextTick()
    expect(reloaded.find('.whats-new').exists()).toBe(false)
  })

  it('shows its card once for a newer version than the dismissed one', async () => {
    localStorage.setItem('rommarcade.whatsNew.dismissed', '0.20.6')
    state.status = ref(baseStatus({ version: '0.20.8', previous_version: '0.20.6' }))
    const wrapper = await mountApp()
    await nextTick()
    await nextTick()

    expect(wrapper.find('.whats-new').exists()).toBe(true)
  })
})

describe('the trimmed top bar', () => {
  it('carries neither the connection pill nor a library refresh button', async () => {
    const wrapper = await mountApp()
    await nextTick()
    await nextTick()

    expect(wrapper.find('.topbar .server-pill').exists()).toBe(false)
    expect(wrapper.find('.topbar [aria-label="Refresh library"]').exists()).toBe(false)
    expect(wrapper.find('.topbar .icon-btn').exists()).toBe(false)
    // The connection state is still on the sidebar footer.
    expect(wrapper.find('.side-status').exists()).toBe(true)
  })
})

describe('the shared fatal copy', () => {
  it('offers Try again and Copy details and never names a tray', async () => {
    state.status = ref(baseStatus({ version: '', previous_version: '' }))
    state.fatal = ref('The RomMArcade service did not answer within 10s.')
    const copied: string[] = []
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: {
        writeText: async (text: string) => {
          copied.push(text)
        },
      },
    })
    const wrapper = await mountApp()
    await nextTick()
    await nextTick()

    const empty = wrapper.get('.view .empty')
    expect(empty.get('h3').text()).toBe("RomMArcade can't start")
    expect(empty.get('p').text()).toBe(
      "The service behind this window isn't answering. Restart RomMArcade. If it still happens, copy the details below into a bug report.",
    )
    expect(empty.text()).not.toContain('tray menu')
    const buttons = empty.findAll('.row button')
    expect(buttons.map((button) => button.text())).toEqual(['Try again', 'Copy details'])

    await buttons[1].trigger('click')
    await nextTick()
    expect(copied).toEqual(['The RomMArcade service did not answer within 10s.'])
  })
})
