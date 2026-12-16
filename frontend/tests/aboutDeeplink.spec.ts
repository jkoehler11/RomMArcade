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
}))

vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({ status: state.status, shellStatus: state.shellStatus }),
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: () => {} }) }))
vi.mock('@/api/client', () => ({ api: { log: async () => ({ lines: [] }) } }))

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

describe('AboutSettings URL scheme dialog (#467)', () => {
  beforeEach(() => {
    state.status = ref({ product: 'RomMArcade', version: '0.21.12', tagline: '' })
    state.shellStatus = ref(null)
  })

  it('shows Registered for a desktop app whose shell registered the scheme', () => {
    state.status = ref({
      product: 'RomMArcade',
      version: '0.21.12',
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

    const text = mountView().text()
    expect(text).toContain('URL handler: Registered')
    expect(text).toContain('The desktop app registers the handler itself on launch; no action is needed.')
    expect(text).not.toContain('packaging/rommarcade-url.desktop')
  })

  it('reports a failed desktop registration with the cause and a remedy', () => {
    state.shellStatus = ref({
      runtime: 'tauri',
      deeplink: { registered: false, error: 'xdg-mime failed' },
      backend: 'bundled',
      backend_error: null,
    })

    const text = mountView().text()
    expect(text).toContain("URL handler: Not registered. Links from RomM won't open the app.")
    expect(text).toContain('Opening games from inside RomMArcade still works.')
    expect(text).toContain('Reopen RomMArcade once to retry registration (xdg-mime failed)')
    expect(text).toContain('use the Python handler files instead.')
  })

  it('uses the generic remedy when the shell supplied no cause', () => {
    state.shellStatus = ref({
      runtime: 'tauri',
      deeplink: { registered: false, error: null },
      backend: 'bundled',
      backend_error: null,
    })

    const text = mountView().text()
    expect(text).toContain('Reopen RomMArcade once to retry registration; if links still don\'t open')
    expect(text).not.toContain('(undefined)')
    expect(text).not.toContain('()')
  })

  it('shows the Python service path copy when the service reports no handler', () => {
    state.status = ref({
      product: 'RomMArcade',
      version: '0.21.12',
      runtime: 'service',
      tagline: '',
      deeplink: { registered: false, error: null },
    })

    const text = mountView().text()
    expect(text).toContain("URL handler: Not registered. Links from RomM won't open the app.")
    expect(text).toContain('Install the handler with packaging/rommarcade-url.desktop, then approve the button in RomM.')
    expect(text).not.toContain('registers the handler itself on launch')
  })

  it('shows Registered when the Python service finds the desktop handler', () => {
    state.status = ref({
      product: 'RomMArcade',
      version: '0.21.12',
      runtime: 'service',
      tagline: '',
      deeplink: { registered: true, error: null },
    })

    const text = mountView().text()
    expect(text).toContain('URL handler: Registered')
    expect(text).toContain('Registered with packaging/rommarcade-url.desktop.')
  })
})
