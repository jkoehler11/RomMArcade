/**
 * #467: the About dialog reports whether a `rommarcade://` handler is
 * installed, and splits its hint by the install type the payload names.
 *
 * In the Tauri window the sidecar's `/api/status` cannot know whether the
 * shell's runtime registration succeeded, so the dialog must read `app_status`
 * (`shellStatus`) there; on the Python service path it reads `/api/status`.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { ref } from 'vue'

const state = vi.hoisted(() => ({
  status: null as unknown as { value: Record<string, unknown> },
  shellStatus: null as unknown as { value: Record<string, unknown> | null },
  copied: [] as string[],
}))

vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({ status: state.status, shellStatus: state.shellStatus }),
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: () => {} }) }))
vi.mock('@/api/client', () => ({ api: { log: async () => ({ lines: [] }) } }))
vi.mock('@/lib/clipboard', () => ({
  copyText: async (text: string) => {
    state.copied.push(text)
    return true
  },
}))

import AboutSettings from '@/components/settings/AboutSettings.vue'

const DialogStub = {
  props: ['visible'],
  template: '<div class="dialog-stub"><slot /></div>',
}

function mountView() {
  return mount(AboutSettings, {
    global: { stubs: { UpdateCard: true, Dialog: DialogStub } },
  })
}

function desktopFailure(error: string | null) {
  return {
    version: '0.21.13',
    build: 'abc1234',
    runtime: 'tauri',
    deeplink: { registered: false, error },
    backend: 'bundled',
    backend_error: null,
  }
}

describe('AboutSettings URL scheme dialog (#467)', () => {
  beforeEach(() => {
    state.status = ref({ product: 'RomMArcade', version: '0.21.13', tagline: '' })
    state.shellStatus = ref(null)
    state.copied = []
  })

  it('shows Registered for a desktop app whose shell registered the scheme', () => {
    state.status = ref({
      product: 'RomMArcade',
      version: '0.21.13',
      runtime: 'service',
      tagline: '',
      deeplink: { registered: false, error: null },
    })
    state.shellStatus = ref({
      runtime: 'tauri',
      deeplink: { registered: true, error: null },
      backend: 'bundled',
      backend_error: null,
    })

    const wrapper = mountView()
    const text = wrapper.text()
    expect(text).toContain('URL handler: Registered')
    expect(text).toContain('The desktop app registers the handler itself on launch; no action is needed.')
    expect(text).not.toContain('packaging/rommarcade-url.desktop')
    expect(text).not.toContain('Copy diagnostics')
  })

  it('tells the desktop user to restart rather than reopen, with the cause on its own line', () => {
    state.shellStatus = ref(desktopFailure('xdg-mime failed'))

    const text = mountView().text()
    expect(text).toContain("URL handler: Not registered. Links from RomM won't open the app.")
    expect(text).toContain('Opening games from inside RomMArcade still works.')
    expect(text).toContain('Close the window and start RomMArcade again to retry registration.')
    expect(text).toContain('Last attempt: xdg-mime failed')
    expect(text).not.toContain('Reopen')
    expect(text).not.toContain('Python handler files')
    expect(text).not.toContain('(xdg-mime failed)')
  })

  it('copies the diagnostics payload for a failed desktop registration', async () => {
    state.shellStatus = ref(desktopFailure('xdg-mime failed'))

    const wrapper = mountView()
    const button = wrapper.findAll('button').find((node) => node.text() === 'Copy diagnostics')
    expect(button).toBeTruthy()
    await button!.trigger('click')
    expect(state.copied).toEqual([
      'RomMArcade 0.21.13 (abc1234)\nruntime: tauri\ndeeplink: not registered (xdg-mime failed)',
    ])
  })

  it('omits the cause line when no error was reported and copies no empty parens', async () => {
    state.shellStatus = ref(desktopFailure(null))

    const wrapper = mountView()
    const text = wrapper.text()
    expect(text).toContain('Close the window and start RomMArcade again to retry registration.')
    expect(text).not.toContain('Last attempt')
    expect(text).not.toContain('(undefined)')

    const button = wrapper.findAll('button').find((node) => node.text() === 'Copy diagnostics')
    await button!.trigger('click')
    expect(state.copied).toEqual([
      'RomMArcade 0.21.13 (abc1234)\nruntime: tauri\ndeeplink: not registered',
    ])
  })

  it('shows the Python service path copy when the service reports no handler', () => {
    state.status = ref({
      product: 'RomMArcade',
      version: '0.21.13',
      runtime: 'service',
      tagline: '',
      deeplink: { registered: false, error: null },
    })

    const text = mountView().text()
    expect(text).toContain("URL handler: Not registered. Links from RomM won't open the app.")
    expect(text).toContain('Install the handler with packaging/rommarcade-url.desktop, then approve the button in RomM.')
    expect(text).not.toContain('registers the handler itself on launch')
    expect(text).toContain('Copy diagnostics')
  })

  it('shows Registered with the plain service hint when the Python handler exists', () => {
    state.status = ref({
      product: 'RomMArcade',
      version: '0.21.13',
      runtime: 'service',
      tagline: '',
      deeplink: { registered: true, error: null },
    })

    const wrapper = mountView()
    const text = wrapper.text()
    expect(text).toContain('URL handler: Registered')
    expect(text).toContain('Links from RomM open the app. No action is needed.')
    expect(text).not.toContain('packaging/rommarcade-url.desktop')
    expect(text).not.toContain('Copy diagnostics')
  })
})
