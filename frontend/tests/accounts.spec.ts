/** #679: several RomM accounts on one server, and who is playing. */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { ref } from 'vue'

const state = vi.hoisted(() => ({
  config: null as unknown as { value: Record<string, unknown> },
  server: null as unknown as { value: Record<string, unknown> },
  load: vi.fn(async () => {}),
  reset: vi.fn(async () => {}),
  use: vi.fn(async () => ({})),
  add: vi.fn(async () => ({})),
}))
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({ get config() { return state.config }, get server() { return state.server }, load: state.load }),
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: () => {} }) }))
vi.mock('@tanstack/vue-query', () => ({ useQueryClient: () => ({ resetQueries: state.reset }) }))
vi.mock('primevue/useconfirm', () => ({ useConfirm: () => ({ require: () => {} }) }))
vi.mock('@/api/client', () => ({ api: { useAccount: state.use, addAccount: state.add, removeAccount: vi.fn() } }))

const Dialog = {
  name: 'Dialog',
  inheritAttrs: false,
  props: ['visible', 'header'],
  template: '<div v-if="visible" class="dialog"><slot /></div>',
}
const InputText = {
  props: ['modelValue'],
  emits: ['update:modelValue'],
  template: '<input :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" />',
}
const global = { stubs: { Dialog, InputText, AppIcon: true } }

const two = [{ id: 1, name: 'alice', own: false }, { id: 2, name: 'bob', own: true }]
function servers(accounts?: unknown[]) {
  return { active_server: 's', servers: [{ id: 's', url: 'http://romm', accounts, account: accounts ? 1 : undefined }] }
}

async function load() {
  // The store is shared for the life of the page; each row gets a new page.
  vi.resetModules()
  return {
    Switcher: (await import('@/components/layout/AccountSwitcher.vue')).default,
    Settings: (await import('@/components/settings/AccountSettings.vue')).default,
  }
}

beforeEach(() => {
  vi.clearAllMocks()
  state.config = ref(servers(two))
  state.server = ref({ user: { id: 1, username: 'alice' } })
})

describe('the account switcher', () => {
  it('is not drawn for one player', async () => {
    const { Switcher } = await load()
    state.config = ref(servers())
    expect(mount(Switcher, { global }).find('button').exists()).toBe(false)
  })

  it('switches and forgets what the last player was shown', async () => {
    const { Switcher } = await load()
    const wrapper = mount(Switcher, { global })
    expect(wrapper.get('.account-button').text()).toContain('alice')
    await wrapper.get('.account-button').trigger('click')
    const rows = wrapper.findAll('.account-row')
    expect(rows.map((row) => row.attributes('aria-pressed'))).toEqual(['true', 'false'])
    await rows[1]!.trigger('click')
    await flushPromises()
    expect(state.use).toHaveBeenCalledWith(2)
    expect(state.reset).toHaveBeenCalled()
    expect(wrapper.find('.dialog').exists()).toBe(false)
  })

  it('stays open and says why when it is refused', async () => {
    const { Switcher } = await load()
    state.use.mockRejectedValueOnce(new Error('A game is running. Close it, then switch.'))
    const wrapper = mount(Switcher, { global })
    await wrapper.get('.account-button').trigger('click')
    await wrapper.findAll('.account-row')[1]!.trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('A game is running')
    expect(state.reset).not.toHaveBeenCalled()
  })
})

describe('the accounts card', () => {
  it('shows who is signed in before there is a second account', async () => {
    const { Settings } = await load()
    state.config = ref(servers())
    const wrapper = mount(Settings, { global })
    expect(wrapper.findAll('.account-row')).toHaveLength(1)
    expect(wrapper.get('.account-row').text()).toContain('alice')
    expect(wrapper.find('[title="Remove account"]').exists()).toBe(false)
  })

  it('adds an account by name and password, or by a code', async () => {
    const { Settings } = await load()
    const wrapper = mount(Settings, { global })
    await wrapper.get('[data-test="add-account"]').trigger('click')
    await wrapper.get('form').trigger('submit')
    expect(state.add).not.toHaveBeenCalled()
    await wrapper.get('#accountUser').setValue('bob')
    await wrapper.get('#accountPass').setValue('secret')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(state.add).toHaveBeenCalledWith({ mode: 'password', username: 'bob', password: 'secret' })
    expect(wrapper.find('.dialog').exists()).toBe(false)

    await wrapper.get('[data-test="add-account"]').trigger('click')
    const pair = wrapper.findAll('button').find((button) => button.text().includes('Pair'))
    await pair!.trigger('click')
    expect(wrapper.emitted('pair')).toHaveLength(1)
  })
})
