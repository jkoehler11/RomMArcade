/** Android hides an emulator's settings from other apps, so the app sends people into the emulator to sign in. */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref } from 'vue'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

/** Windows checks the source out with CRLF. */
const source = (path: string): string => readFileSync(resolve(__dirname, '../src', path), 'utf8').replace(/\r\n/g, '\n')

const shell = vi.hoisted(() => ({ android: true }))
vi.mock('@/lib/tauri', async (original) => ({ ...(await original<object>()), isAndroidShell: () => shell.android }))
vi.mock('@/composables/useStatus', () => ({ useStatusStore: () => ({ emulationReady: ref(true) }) }))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: () => {} }) }))
vi.mock('@/api/client', () => ({
  api: {
    romAchievements: async () => ({ count: 0, achievements: [] }),
    cheevos: async () => ({
      account: {}, unsupported: [],
      accounts: [{ emulator: 'retroarch', name: 'RetroArch', signed_in: false, username: '', token_set: false, platforms: {} }],
    }),
  },
}))

import GameAchievementsTab from '@/components/game/GameAchievementsTab.vue'
import { androidSignInStep } from '@/lib/achievementsSignIn'
import type { RomDetail } from '@/api/types'

async function gate(): Promise<string> {
  const rom = { id: 1, name: 'Contra', mapping: { launcher: 'retroarch', launcher_name: 'RetroArch', platform: 'nes' } } as unknown as RomDetail
  const wrapper = mount(GameAchievementsTab, {
    props: { rom },
    global: { plugins: [[VueQueryPlugin, { queryClient: new QueryClient() }]], stubs: { RouterLink: RouterLinkStub } },
  })
  await flushPromises()
  await vi.waitFor(() => expect(wrapper.find('.ach-gate').exists()).toBe(true))
  const text = wrapper.get('.ach-gate').text()
  wrapper.unmount()
  return text
}

describe('RetroAchievements on Android', () => {
  beforeEach(() => { shell.android = true })

  it('says where to sign in inside the emulator', async () => {
    const text = await gate()
    expect(text).toContain('Settings → Achievements')
    expect(text).not.toContain('Open Emulators')
  })

  it('still sends a computer to the Emulators page', async () => {
    shell.android = false
    expect(await gate()).toContain('Open Emulators')
  })

  it('names the settings screen when the menu is not known', () => {
    expect(androidSignInStep('flycast', 'Flycast')).toBe("Look for RetroAchievements in Flycast's settings.")
  })

  it('leaves the account form off the Emulators page', () => {
    const view = source('views/EmulatorsView.vue')
    expect(view).toContain('v-if="cheevos && android"')
    expect(view).toContain('v-else-if="cheevos" class="card"')
  })
})

describe('the search sheet', () => {
  it('covers a phone on its side as well as upright', () => {
    const modal = source('components/search/SearchModal.vue')
    expect(modal).toContain('@media (max-width: 699px), (max-height: 499px) {\n  .p-dialog.search-modal {')
    expect(modal).toContain('env(safe-area-inset-left)')
  })
})
