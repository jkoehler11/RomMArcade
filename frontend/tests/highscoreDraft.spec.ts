/**
 * #307: the highscore card shares the gate and the trip, so it shares the rule.
 *
 * Clean fields re-seed on activation from the saved config; dirty ones survive
 * the trip to Settings -> Big Picture and back.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { ref } from 'vue'

const state = vi.hoisted(() => ({ config: null as unknown as { value: Record<string, unknown> } }))

vi.mock('@/composables/useStatus', () => ({
  useStatusStore: () => ({
    config: state.config,
    status: ref({}),
    refreshConfig: async () => {},
  }),
}))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: () => {} }) }))
vi.mock('@/api/client', () => ({
  api: {
    saveConfig: async () => ({}),
    highscoreStatus: async () => ({
      decoder: { installed: false },
      definitions_count: 0,
      known_games: 0,
      java: '',
    }),
  },
}))

import HighscoreSettings from '@/components/settings/HighscoreSettings.vue'

function mountCard() {
  const queryClient = new QueryClient()
  return mount(HighscoreSettings, {
    global: {
      plugins: [[VueQueryPlugin, { queryClient }] as [typeof VueQueryPlugin, { queryClient: QueryClient }]],
      stubs: {
        ToggleSwitch: true,
        AppIcon: true,
        // PrimeVue needs its plugin for the real input; a plain one carries the
        // same contract for a draft test.
        InputText: {
          props: ['modelValue'],
          template: '<input :value="modelValue" @input="$emit(\'update:modelValue\', $event.target.value)" />',
        },
      },
    },
  })
}

beforeEach(() => {
  state.config = ref({ highscores: { decoder: '/old/hi2txt.jar', definitions: '', java: '', hiscore_dat: '' } })
})

describe('highscore draft (#307)', () => {
  it('seeds from the saved config', () => {
    const wrapper = mountCard()
    const input = wrapper.find('#hi2txtDecoder')
    expect((input.element as HTMLInputElement).value).toBe('/old/hi2txt.jar')
  })

  it('re-seeds from the config when the card is re-entered clean', async () => {
    const wrapper = mountCard()
    state.config.value = { highscores: { decoder: '/new/hi2txt.jar', definitions: '', java: '', hiscore_dat: '' } }
    // The shell caches the card; the composable is what decides whether the
    // stale-looking value is kept. Clean -> the config wins.
    const activated = wrapper.vm as unknown as { $: { setupState: { draft?: { onActivate: () => void } } } }
    activated.$.setupState.draft?.onActivate()
    await wrapper.vm.$nextTick()
    expect((wrapper.find('#hi2txtDecoder').element as HTMLInputElement).value).toBe('/new/hi2txt.jar')
  })
})
