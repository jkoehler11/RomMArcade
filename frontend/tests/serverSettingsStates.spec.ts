/**
 * #77: `statusLine` was a ref seeded at mount and only ever written by Test,
 * so after a successful save + reload the line still described the address that
 * had just been replaced (a stale red "can't contain spaces" survived a save).
 * The line now derives from the server on disk; only a Test result outranks it.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'

const state = vi.hoisted(() => ({
  server: null as unknown as { value: Record<string, unknown> },
  config: null as unknown as { value: Record<string, unknown> },
  saved: [] as unknown[],
  toasts: [] as string[],
  load: vi.fn(),
  testServer: vi.fn(),
}))

vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({ server: state.server, config: state.config, load: state.load }),
}))
vi.mock('@/composables/useToasts', () => ({
  useToasts: () => ({ toast: (message: string) => state.toasts.push(message) }),
}))
vi.mock('@tanstack/vue-query', () => ({
  useQueryClient: () => ({ invalidateQueries: async () => undefined }),
}))
vi.mock('primevue/useconfirm', () => ({ useConfirm: () => ({ require: () => {} }) }))
vi.mock('@/api/client', () => ({
  ApiError: class ApiError extends Error {},
  api: {
    saveConfig: async (body: unknown) => {
      state.saved.push(body)
      return {}
    },
    testServer: (...args: unknown[]) => state.testServer(...args),
    removeServer: async () => ({}),
    activateServer: async () => ({ server: {} }),
    pairStart: async () => ({}),
    pairPoll: async () => ({ status: 'pending' }),
  },
}))

import ServerSettings from '@/components/settings/ServerSettings.vue'

const InputTextStub = defineComponent({
  props: { modelValue: { type: String, default: '' } },
  emits: ['update:modelValue'],
  setup(props, { emit }) {
    return () => h('input', {
      value: props.modelValue,
      onInput: (event: Event) => emit('update:modelValue', (event.target as HTMLInputElement).value),
    })
  },
})

const UNREACHABLE = {
  configured: true,
  id: 's1',
  name: 'nas',
  url: 'http://old.example:7676',
  reachable: false,
  version: '',
  user: null,
  error: 'No RomM server answered at http://old.example:7676 ([Errno 111] Connection refused).',
}

function mountView() {
  return mount(ServerSettings, {
    global: {
      stubs: { InputText: InputTextStub, Select: true, Dialog: true },
    },
  })
}

function statusText(wrapper: ReturnType<typeof mountView>) {
  return wrapper.get('.server-status').text()
}

describe('Server settings status line', () => {
  beforeEach(() => {
    state.saved = []
    state.toasts = []
    state.load = vi.fn(async () => undefined)
    state.testServer = vi.fn()
    state.server = ref({ ...UNREACHABLE })
    state.config = ref({
      servers: [{ id: 's1', url: UNREACHABLE.url, name: 'nas', auth: { mode: 'token', has_secret: true } }],
      active_server: 's1',
    })
  })

  it('describes an unreachable server in a sentence, not the raw error', () => {
    const wrapper = mountView()

    const line = statusText(wrapper)
    expect(line).toBe("RomM didn't answer at http://old.example:7676. Check the address and that RomM is running.")
    expect(line).not.toContain('Errno')
    expect(wrapper.get('.server-status').classes()).toContain('bad')
  })

  it('says credentials, not address, when RomM answered 401', () => {
    state.server = ref({
      ...UNREACHABLE,
      error: 'The RomM server refused those credentials.',
      error_code: 401,
    })

    const wrapper = mountView()

    const line = statusText(wrapper)
    expect(line).toContain('refused the credentials')
    expect(line).not.toContain('Check the address')
    expect(wrapper.get('.server-status').classes()).toContain('bad')
  })

  it('re-describes the server after a save, without a reload', async () => {
    const wrapper = mountView()
    expect(wrapper.get('.server-status').classes()).toContain('bad')

    // The user corrects the address; the probe after saving finds it alive.
    state.load.mockImplementation(async () => {
      state.server.value = {
        configured: true, id: 's1', name: 'nas', url: 'http://new.example:8080/romm',
        reachable: true, version: '0.19.1', user: { username: 'james' }, error: '',
      }
    })
    await wrapper.get('#srvUrl').setValue('http://new.example:8080/romm')
    await wrapper.get('button.primary').trigger('click')
    await flushPromises()

    expect(state.saved).toHaveLength(1)
    expect(statusText(wrapper)).toBe('Reachable · RomM 0.19.1 · james')
    expect(wrapper.get('.server-status').classes()).toContain('good')
    expect(wrapper.get('.server-status').classes()).not.toContain('bad')
    expect(state.toasts).toContain('Server saved')
  })

  it('shows the test result until a save replaces it', async () => {
    const wrapper = mountView()
    let resolve: (value: unknown) => void = () => {}
    state.testServer = vi.fn(() => new Promise((done) => { resolve = done }))

    const testButton = wrapper.findAll('button').find((button) => button.text().includes('Test'))!
    await testButton.trigger('click')
    expect(statusText(wrapper)).toBe('Testing…')

    resolve({ version: '0.19.1', user: { username: 'james' } })
    await flushPromises()
    expect(statusText(wrapper)).toBe('Reachable · RomM 0.19.1 · james')
    expect(wrapper.get('.server-status').classes()).toContain('good')
  })

  it('says how to fix a missing server', () => {
    state.server = ref({ configured: false })
    state.config = ref({ servers: [], active_server: '' })

    const wrapper = mountView()

    expect(wrapper.text()).toContain('No server yet. Add the address of your RomM server below.')
    expect(statusText(wrapper)).toBe('')
  })
})
