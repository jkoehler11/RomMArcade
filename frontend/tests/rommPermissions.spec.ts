import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import type { ServerPermissions } from '@/api/types'

const serverPermissions = vi.hoisted(() => vi.fn())
vi.mock('@/api/client', () => ({ api: { serverPermissions } }))

import RomMPermissions from '@/components/settings/RomMPermissions.vue'

const row = (words: string, granted: boolean, account_has = true) => ({ scope: words, words, granted, account_has })

async function show(answer: ServerPermissions) {
  serverPermissions.mockResolvedValue(answer)
  const wrapper = mount(RomMPermissions, { props: { signIn: 'a' } })
  await flushPromises()
  return wrapper
}

describe('RomM permissions', () => {
  beforeEach(() => { serverPermissions.mockReset() })

  it('separates what pairing again brings from what the account lacks', async () => {
    const wrapper = await show({
      known: true,
      permissions: [row('Browse your games', true), row('Run library scans', false), row('Add and change platforms', false, false)],
    })

    expect(wrapper.get('[data-test="permissions-granted"]').text()).toContain('Browse your games')
    expect(wrapper.get('[data-test="permissions-pairable"]').text()).toContain('Run library scans')
    expect(wrapper.get('[data-test="permissions-withheld"]').text()).toContain('Add and change platforms')
    await wrapper.get('[data-test="permissions-pair"]').trigger('click')
    expect(wrapper.emitted('pair')).toHaveLength(1)
  })

  it('offers no pairing that would change nothing', async () => {
    const withheld = await show({ known: true, permissions: [row('Add and change platforms', false, false)] })
    expect(withheld.find('[data-test="permissions-pair"]').exists()).toBe(false)

    const all = await show({ known: true, permissions: [row('Browse your games', true)] })
    expect(all.find('[data-test="permissions-all"]').exists()).toBe(true)
    expect(all.find('[data-test="permissions-pair"]').exists()).toBe(false)
  })

  it('says so when RomM cannot tell, and asks again after a new sign-in', async () => {
    const wrapper = await show({ known: false, permissions: [] })
    expect(wrapper.find('[data-test="permissions-unknown"]').exists()).toBe(true)

    serverPermissions.mockRejectedValue(new Error('The RomM server did not answer.'))
    await wrapper.setProps({ signIn: 'b' })
    await flushPromises()
    expect(serverPermissions).toHaveBeenCalledTimes(2)
    expect(wrapper.get('[data-test="permissions-failed"]').text()).toBe('The RomM server did not answer.')
  })
})
