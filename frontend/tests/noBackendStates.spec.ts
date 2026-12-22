/**
 * #461: the Tauri shell's boot gate and its no-backend state.
 *
 * The gate is decided from `app_status` before any `/api/*` call: without the
 * app's own server there is no API behind the page.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { nextTick } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { VueQueryPlugin } from '@tanstack/vue-query'
import { createQueryClient } from '@/api/queryClient'
import { useStatusStore } from '@/composables/useStatus'
import { useToasts } from '@/composables/useToasts'
import StateBView from '@/components/layout/StateBView.vue'

const shell = vi.hoisted(() => ({
  isTauri: true,
  status: vi.fn(),
  retry: vi.fn(),
  windowAction: vi.fn(),
}))
vi.mock('@/lib/tauri', () => ({
  isTauri: () => shell.isTauri,
  isAndroidShell: () => false,
  tauriAppStatus: (...args: unknown[]) => shell.status(...args),
  tauriBackendRetry: (...args: unknown[]) => shell.retry(...args),
  tauriWindowAction: (...args: unknown[]) => shell.windowAction(...args),
  tauriWindowFullscreen: async () => ({ supported: true, fullscreen: false }),
  tauriOnMaximized: async () => () => {},
  tauriOnTrayNavigate: async () => () => {},
  tauriOnTrayHidden: async () => () => {},
  tauriIsMaximized: async () => false,
  tauriResize: async () => {},
}))

const calls = vi.hoisted(() => ({ status: 0, config: 0 }))
vi.mock('@/api/client', () => ({
  ApiError: class ApiError extends Error {},
  api: {
    status: vi.fn(async () => {
      calls.status += 1
      return { version: '0.21.12', configured: true, update: { available: false }, lock: { enabled: false } }
    }),
    config: vi.fn(async () => {
      calls.config += 1
      return { config: {} }
    }),
    windowAction: vi.fn(async () => ({ supported: true })),
    windowFullscreen: vi.fn(async () => ({ supported: false })),
  },
}))

function appStatus(overrides: Record<string, unknown> = {}) {
  return {
    version: '0.21.12',
    build: 'abc1234',
    runtime: 'tauri',
    maximized: null,
    backend_error: null,
    ...overrides,
  }
}

const ERROR = 'could not open a local port'

function stubClipboard(copied: string[]) {
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: {
      writeText: async (text: string) => {
        copied.push(text)
      },
    },
  })
}

const queryClient = createQueryClient()

function mountB(overrides: Record<string, unknown> = {}) {
  const store = useStatusStore()
  store.shellStatus.value = appStatus({ backend_error: ERROR, ...overrides })
  store.gate.value = 'failed'
  return mount(StateBView, {
    attachTo: document.body,
    global: { plugins: [[VueQueryPlugin, { queryClient }] as unknown as never] },
  })
}

beforeEach(() => {
  vi.restoreAllMocks()
  calls.status = 0
  calls.config = 0
  shell.isTauri = true
  shell.status.mockReset()
  shell.status.mockResolvedValue(appStatus())
  shell.retry.mockReset()
  shell.retry.mockResolvedValue(appStatus({ backend_error: ERROR }))
  shell.windowAction.mockReset()
  shell.windowAction.mockResolvedValue({ supported: true })
  const store = useStatusStore()
  store.gate.value = 'checking'
  store.shellStatus.value = null
  store.status.value = null
  store.config.value = null
  store.ready.value = false
  store.fatal.value = ''
  useToasts().entries.value = []
})

afterEach(() => {
  vi.useRealTimers()
})

describe('the Tauri boot gate', () => {
  it('paints State B when the server did not start and makes zero /api requests', async () => {
    shell.status.mockResolvedValue(appStatus({ backend_error: ERROR }))
    await useStatusStore().load()

    expect(useStatusStore().gate.value).toBe('failed')
    expect(useStatusStore().shellStatus.value?.backend_error).toBe(ERROR)
    expect(calls.status).toBe(0)
    expect(calls.config).toBe(0)
  })

  it('runs the ordinary boot when the server runs', async () => {
    shell.status.mockResolvedValue(appStatus())

    await useStatusStore().load()

    expect(useStatusStore().gate.value).toBe('app')
    expect(calls.status).toBe(1)
    expect(useStatusStore().ready.value).toBe(true)
  })

  it('loading again keeps the page up, so a setup that saves does not start over', async () => {
    const store = useStatusStore()
    await store.load()
    let answer: (value: unknown) => void = () => {}
    shell.status.mockReturnValue(new Promise((done) => { answer = done }))
    const again = store.load()
    expect(store.gate.value).toBe('app')
    answer(appStatus())
    await again
    expect(store.gate.value).toBe('app')
    expect(calls.status).toBe(2)
  })

  it('falls back to the service boot when app_status itself rejects', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    shell.status.mockRejectedValue(new Error('no ipc'))

    await useStatusStore().load()

    expect(useStatusStore().gate.value).toBe('app')
    expect(calls.status).toBe(1)
  })
})

describe('State B — service not answering', () => {
  it('renders the failure copy, alert body, Details with the error, and no Open log', async () => {
    const wrapper = mountB()
    await nextTick()

    expect(wrapper.get('h3').text()).toBe("RomMArcade's service isn't answering")
    expect(wrapper.get('p[role="alert"]').text()).toBe(
      "The local part of RomMArcade that talks to your RomM server didn't start, or stopped. Your library and settings are unchanged. Try again; if it keeps happening, copy the details below into a bug report.",
    )
    expect(wrapper.get('.empty').classes()).toContain('bad')
    expect(wrapper.get('details .raw').text()).toContain(ERROR)
    expect(wrapper.findAll('.empty .row button').map((button) => button.text())).toEqual([
      'Try again',
      'Copy details',
    ])
    expect(wrapper.text()).not.toContain('Open log')
  })

  it('names the landmark and moves focus to the heading', async () => {
    const wrapper = mountB()
    await nextTick()
    await nextTick()

    expect(wrapper.get('main').attributes('aria-labelledby')).toBe('state-b-heading')
    expect(document.activeElement).toBe(wrapper.get('h3').element)
  })

  it('keeps the primary focusable and aria-disabled while retrying, and repaints Details from the answer', async () => {
    let resolveRetry!: (value: unknown) => void
    shell.retry.mockImplementation(() => new Promise((resolve) => {
      resolveRetry = resolve
    }))
    const wrapper = mountB()
    await nextTick()
    const primary = wrapper.get('.empty .row button.primary')
    ;(primary.element as HTMLElement).focus()

    await primary.trigger('click')
    await nextTick()

    // Pending: early flip, busy look, focus kept, no native disabled.
    expect(shell.retry).toHaveBeenCalledTimes(1)
    expect(primary.text()).toBe('Trying again…')
    expect(primary.attributes('aria-disabled')).toBe('true')
    expect(primary.attributes('disabled')).toBeUndefined()
    expect(primary.classes()).toContain('installing')
    expect(primary.classes()).toContain('retry-primary')
    expect(document.activeElement).toBe(primary.element)
    expect(wrapper.find('details').exists()).toBe(true)
    expect(wrapper.get('.empty .row button.ghost').attributes('aria-disabled')).toBeUndefined()

    // A second activation before the first resolves is swallowed synchronously.
    ;(primary.element as HTMLElement).click()
    await nextTick()
    expect(shell.retry).toHaveBeenCalledTimes(1)

    // Resolve with a fresh failure: Details replaced in place, label restored.
    resolveRetry(appStatus({ backend_error: 'out of ports' }))
    await flushPromises()
    await nextTick()

    expect(primary.text()).toBe('Try again')
    expect(primary.attributes('aria-disabled')).toBeUndefined()
    expect(primary.classes()).not.toContain('installing')
    expect(wrapper.get('details .raw').text()).toContain('out of ports')
    expect(wrapper.get('details .raw').text()).not.toContain(ERROR)
    expect(document.activeElement).toBe(primary.element)
  })

  it('appends a rejection to Details, keeps the body, and re-enables Try again', async () => {
    shell.retry.mockRejectedValue(new Error('backend retry did not complete: Cancelled'))
    const wrapper = mountB()
    await nextTick()
    const primary = wrapper.get('.empty .row button.primary')
    const body = wrapper.get('p[role="alert"]').text()

    await primary.trigger('click')
    await nextTick()
    await nextTick()

    expect(useStatusStore().gate.value).toBe('failed')
    expect(primary.text()).toBe('Try again')
    expect(primary.attributes('aria-disabled')).toBeUndefined()
    expect(wrapper.get('details .raw').text()).toContain('backend retry did not complete: Cancelled')
    expect(wrapper.get('details .raw').text()).toContain(ERROR)
    expect(wrapper.get('p[role="alert"]').text()).toBe(body)
  })

  it('copies the build stamp, and error from Copy details', async () => {
    vi.useFakeTimers()
    const copied: string[] = []
    stubClipboard(copied)
    const wrapper = mountB()
    await nextTick()

    await wrapper.get('.empty .row button.ghost').trigger('click')
    await nextTick()

    expect(copied).toEqual([`RomMArcade 0.21.12 (abc1234) · tauri\n${ERROR}`])
    expect(useToasts().entries.value.map((entry) => entry.message)).toContain('Details copied')
  })

  it('declares min-width: 16ch on State B primary only, and an aria-disabled busy rule', async () => {
    // happy-dom has no layout: the width itself is measured on the artifact in
    // real Chromium.  Here the declaration and its scope are the subjects.
    const source = readFileSync(resolve(process.cwd(), 'src/components/layout/StateBView.vue'), 'utf8')
    expect(source).toMatch(/\.retry-primary\s*\{[^}]*min-width:\s*16ch\s*;?[^}]*\}/)
    const wrapper = mountB()
    await nextTick()
    expect(wrapper.get('.empty .row button.primary').classes()).toContain('retry-primary')
    expect(wrapper.get('.empty .row button.ghost').classes()).not.toContain('retry-primary')

    const css = readFileSync(resolve(process.cwd(), 'src/assets/arcade.css'), 'utf8')
    expect(css).toMatch(
      /\.btn\.installing\[aria-disabled="true"\]\s*\{\s*opacity:\s*1\s*;\s*cursor:\s*progress\s*;\s*\}/,
    )
  })
})

function frontendSources(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    if (name === 'node_modules' || name.startsWith('.')) continue
    const full = join(dir, name)
    if (statSync(full).isDirectory()) frontendSources(full, out)
    else if (/\.(ts|vue|css)$/.test(name)) out.push(full)
  }
  return out
}

describe('shared fatal copy', () => {
  it('keeps the tray-menu sentence out of reachable frontend source', () => {
    const hits = frontendSources(resolve(process.cwd(), 'src'))
      .filter((file) => readFileSync(file, 'utf8').includes('tray menu'))
    expect(hits).toEqual([])
  })
})
