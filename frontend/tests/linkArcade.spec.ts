/**
 * The phone's side of linking an arcade (#626): the confirm screen, the
 * password RomM asks for when the phone holds a device-bound token, fewer
 * scopes, cancel, and the machine picker.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { reactive, ref } from 'vue'

const route = reactive({ query: {} as Record<string, string>, params: {} as Record<string, string>, path: '/link' })
const push = vi.fn()
vi.mock('vue-router', async (importOriginal) => {
  const actual = await importOriginal<typeof import('vue-router')>()
  return { ...actual, useRoute: () => route, useRouter: () => ({ push, replace: push }) }
})

const api = vi.hoisted(() => ({
  arcades: vi.fn(),
  arcadeSend: vi.fn(),
  arcadePending: vi.fn(),
  arcadeApprove: vi.fn(),
  arcadeDeny: vi.fn(),
  arcadeSelect: vi.fn(),
  arcadeForget: vi.fn(),
  arcadeLink: vi.fn(),
}))
vi.mock('@/api/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/client')>()
  return { ...actual, api }
})

const configured = ref(true)
vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    status: ref({ get configured() { return configured.value } }),
    server: ref({ url: 'https://romm.home', user: { username: 'james' } }),
  }),
}))
const toast = vi.fn()
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast }) }))

const scanner = vi.hoisted(() => ({
  checkPermissions: vi.fn(async () => 'granted'),
  requestPermissions: vi.fn(),
  scan: vi.fn(),
  cancel: vi.fn(async () => {}),
  Format: { QRCode: 'QR_CODE' },
}))
vi.mock('@tauri-apps/plugin-barcode-scanner', () => scanner)
vi.mock('@/lib/tauri', async (importOriginal) => ({ ...await importOriginal<typeof import('@/lib/tauri')>(), isAndroidShell: () => true }))

import PrimeVue from 'primevue/config'
import { ApiError } from '@/api/client'
import LinkArcadeView from '@/views/LinkArcadeView.vue'
import { takePendingLink } from '@/lib/pendingLink'
import MachinePicker from '@/components/layout/MachinePicker.vue'
import { useArcades } from '@/composables/useArcades'

const sent = {
  user_code: 'WXYZ-1234',
  server: 'https://romm.home',
  target: { host: '192.168.1.5:41234', name: 'cabinet', id: 'arc-1' },
}
const pending = {
  server: 'https://romm.home',
  user: 'james',
  name: 'cabinet',
  platform: 'linux',
  requested: [{ scope: 'roms.read', words: 'Browse your games' }],
  allowed: [{ scope: 'roms.read', words: 'Browse your games' }],
  missing: [],
}

function render() {
  return mount(LinkArcadeView, { global: { plugins: [PrimeVue], stubs: { AppIcon: true } } })
}

describe('LinkArcadeView', () => {
  beforeEach(() => {
    configured.value = true
    route.query = { url: 'rommarcade://link?v=1&host=192.168.1.5:41234&key=k&name=cabinet&id=arc-1' }
    localStorage.clear()
    scanner.scan.mockReset()
    api.arcadeSend.mockResolvedValue(sent)
    api.arcades.mockResolvedValue({ arcades: [], selected: '' })
  })
  afterEach(() => vi.clearAllMocks())

  it('shows Set up this machine? and approves under the name typed', async () => {
    api.arcadePending.mockResolvedValue(pending)
    api.arcadeApprove.mockResolvedValue({ arcade: { id: 'arc-1', name: 'Living room cabinet' } })
    const wrapper = render()
    await flushPromises()
    expect(api.arcadeSend).toHaveBeenCalledWith({ url: route.query.url })
    expect(api.arcadePending).toHaveBeenCalledWith({ user_code: 'WXYZ-1234', id: 'arc-1' })
    expect(wrapper.text()).toContain('Set up this machine?')
    expect(wrapper.text()).toContain('https://romm.home')
    expect(wrapper.text()).toContain('james')
    expect(wrapper.text()).toContain('Browse your games')
    await wrapper.get('#linkName').setValue('Living room cabinet')
    await wrapper.get('[data-test="approve"]').trigger('click')
    await flushPromises()
    expect(api.arcadeApprove).toHaveBeenCalledWith({
      url: route.query.url,
      user_code: 'WXYZ-1234',
      scopes: ['roms.read'],
      name: 'Living room cabinet',
      target: sent.target,
    })
    expect(wrapper.text()).toContain('Living room cabinet is set up.')
  })

  it('asks for the RomM password when the phone token is device-bound, and uses it to approve', async () => {
    api.arcadePending
      .mockRejectedValueOnce(new ApiError('RomM asks for your password', 403, { code: 'needs_password' }))
      .mockResolvedValueOnce(pending)
    api.arcadeApprove.mockResolvedValue({ arcade: { id: 'arc-1', name: 'cabinet' } })
    const wrapper = render()
    await flushPromises()
    expect(wrapper.text()).toContain('Approve with your RomM password')
    expect((wrapper.get('#linkUser').element as HTMLInputElement).value).toBe('james')
    await wrapper.get('#linkPass').setValue('pw')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.arcadePending).toHaveBeenLastCalledWith({ user_code: 'WXYZ-1234', id: 'arc-1', username: 'james', password: 'pw' })
    await wrapper.get('[data-test="approve"]').trigger('click')
    await flushPromises()
    expect(api.arcadeApprove.mock.calls[0][0]).toMatchObject({ username: 'james', password: 'pw' })
  })

  it('names the scopes the account cannot give and approves the rest only when agreed', async () => {
    api.arcadePending.mockResolvedValue({ ...pending, missing: [{ scope: 'tasks.run', words: 'Run library scans' }] })
    const wrapper = render()
    await flushPromises()
    expect(wrapper.get('[data-test="fewer"]').text()).toContain('Run library scans')
    const button = wrapper.get('[data-test="approve"]')
    expect(button.attributes('disabled')).toBeDefined()
    await wrapper.get('[data-test="fewer"] input').setValue(true)
    expect(wrapper.get('[data-test="approve"]').attributes('disabled')).toBeUndefined()
  })

  it('Cancel denies the arcade in RomM', async () => {
    api.arcadePending.mockResolvedValue(pending)
    api.arcadeDeny.mockResolvedValue({ ok: true })
    const wrapper = render()
    await flushPromises()
    const cancel = wrapper.findAll('button').find((button) => button.text() === 'Cancel')!
    await cancel.trigger('click')
    await flushPromises()
    expect(api.arcadeDeny).toHaveBeenCalledWith({ user_code: 'WXYZ-1234' })
    expect(wrapper.text()).toContain('shows that the phone declined')
  })

  it('says what to check when the arcade cannot be reached', async () => {
    api.arcadeSend.mockRejectedValue(new ApiError("Can't reach cabinet. Make sure your phone is on the same network and the code is still on its screen.", 504, { code: 'unreachable' }))
    const wrapper = render()
    await flushPromises()
    expect(wrapper.get('[data-test="link-error"]').text()).toContain('same network')
    expect(wrapper.text()).toContain('Scan again')
  })

  it('sends a phone that is not signed in to sign in first', async () => {
    api.arcadeSend.mockRejectedValue(new ApiError('Sign in to RomM on this phone first.', 400, { code: 'not_signed_in', server: 'http://nas:8080' }))
    const wrapper = render()
    await flushPromises()
    await wrapper.get('[data-test="sign-in"]').trigger('click')
    await flushPromises()
    // The machine's own server is offered, and the code waits for the sign-in.
    expect(push).toHaveBeenCalledWith({ path: '/setup', query: { server: 'http://nas:8080' } })
    expect(takePendingLink()).toBe(route.query.url)
    expect(takePendingLink()).toBe('')
  })

  it('closes the camera when the page is left', async () => {
    route.query = {}
    scanner.scan.mockReturnValue(new Promise(() => {}))
    const wrapper = render()
    await wrapper.get('[data-test="scan"]').trigger('click')
    await flushPromises()
    expect(scanner.scan).toHaveBeenCalledOnce()
    wrapper.unmount()
    await vi.waitFor(() => expect(scanner.cancel).toHaveBeenCalledOnce())
  })

  it('links a machine that is set up already after one question, without RomM', async () => {
    api.arcadeSend.mockResolvedValue({ manage_only: true, server: 'https://romm.home', target: { host: 'h', name: 'desk', id: 'pc-1' } })
    api.arcadeLink.mockResolvedValue({ arcade: { id: 'pc-1', name: 'Office' } })
    api.arcadeSelect.mockResolvedValue({ arcades: [], selected: 'pc-1' })
    const wrapper = render()
    await flushPromises()
    expect(wrapper.text()).toContain('Manage this machine?')
    expect(api.arcadeLink).not.toHaveBeenCalled()
    await wrapper.get('#manageName').setValue('Office')
    await wrapper.get('[data-test="link-only"]').trigger('click')
    await flushPromises()
    expect(api.arcadeLink).toHaveBeenCalledWith({ url: route.query.url, name: 'Office' })
    expect(api.arcadePending).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('Office is linked.')
    // Android opens the app with the same link again: it is not asked twice.
    api.arcadeSend.mockClear()
    render()
    await flushPromises()
    expect(api.arcadeSend).not.toHaveBeenCalled()
    expect(push).toHaveBeenCalledWith('/')
    expect(JSON.stringify(localStorage)).not.toContain('manage')
    await wrapper.get('[data-test="manage"]').trigger('click')
    await flushPromises()
    expect(push).toHaveBeenCalledWith('/arcade/pc-1')
  })
})

describe('MachinePicker', () => {
  afterEach(() => vi.clearAllMocks())

  it('is not shown with no arcade linked', async () => {
    api.arcades.mockResolvedValue({ arcades: [], selected: '' })
    await useArcades().load()
    const wrapper = mount(MachinePicker)
    expect(wrapper.find('select').exists()).toBe(false)
  })

  it('lists This phone first, then each arcade, and opens the chosen one', async () => {
    const list = { arcades: [{ id: 'arc-1', name: 'Living room cabinet', server: 's', host: 'h', linked_at: '' }], selected: '' }
    api.arcades.mockResolvedValue(list)
    api.arcadeSelect.mockResolvedValue({ ...list, selected: 'arc-1' })
    await useArcades().load()
    const wrapper = mount(MachinePicker)
    const options = wrapper.findAll('option').map((option) => option.text())
    expect(options).toEqual(['This phone', 'Living room cabinet'])
    await wrapper.get('select').setValue('arc-1')
    await flushPromises()
    expect(api.arcadeSelect).toHaveBeenCalledWith('arc-1')
    expect(push).toHaveBeenCalledWith('/arcade/arc-1')
  })
})
