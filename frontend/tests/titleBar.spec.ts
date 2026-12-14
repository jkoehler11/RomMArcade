import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { createMemoryHistory, createRouter } from 'vue-router'
import TitleBar from '@/components/layout/TitleBar.vue'
import { useDownloadsStore } from '@/composables/useDownloads'
import { api } from '@/api/client'
import { VueQueryPlugin } from '@tanstack/vue-query'
import { createQueryClient } from '@/api/queryClient'

function mountBar(props: Record<string, unknown> = {}) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/', name: 'library', component: { template: '<div />' } }],
  })
  const wrapper = mount(TitleBar, {
    props,
    attachTo: document.body,
    global: { plugins: [router, [VueQueryPlugin, { queryClient: createQueryClient() }] as unknown as never] },
  })
  // Every row starts with no running job: a row that sets one must not leave
  // the next row's Close press opening the confirm dialog (#365).
  useDownloadsStore().jobs.value = []
  return wrapper
}

describe('TitleBar', () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  it('offers the three window controls with names, not glyphs', () => {
    const wrapper = mountBar()
    const labels = wrapper.findAll('.window-controls button').map((button) => button.attributes('aria-label'))
    expect(labels).toEqual(['Minimize', 'Maximize', 'Close'])
  })

  it('sends every control to the shell, which owns the frame', async () => {
    const call = vi.spyOn(api, 'windowAction').mockResolvedValue({ supported: true })
    const wrapper = mountBar()
    for (const [label, action] of [['Minimize', 'minimize'], ['Maximize', 'maximize'], ['Close', 'close']] as const) {
      await wrapper.get(`button[aria-label="${label}"]`).trigger('click')
      expect(call).toHaveBeenLastCalledWith(action)
    }
  })

  it('maximises on a double-click of the strip, and not from a control', async () => {
    const call = vi.spyOn(api, 'windowAction').mockResolvedValue({ supported: true })
    const wrapper = mountBar()
    await wrapper.get('.titlebar').trigger('dblclick')
    expect(call).toHaveBeenLastCalledWith('maximize')
    call.mockClear()
    await wrapper.get('button[aria-label="Close"]').trigger('dblclick')
    expect(call).not.toHaveBeenCalled()
  })

  it('does not start a drag the shell cannot perform', async () => {
    const call = vi.spyOn(api, 'windowAction').mockResolvedValue({ supported: true })
    const still = mountBar()
    await still.get('.titlebar').trigger('pointerdown', { button: 0, screenX: 10, screenY: 10 })
    expect(call).not.toHaveBeenCalled()

    const movable = mountBar({ movable: true })
    await movable.get('.titlebar').trigger('pointerdown', { button: 0, screenX: 10, screenY: 10 })
    expect(call).toHaveBeenLastCalledWith('drag', { x: 10, y: 10 })
  })

  it('marks a preview and disables what cannot act, and does neither in a window', () => {
    const preview = mountBar({ preview: true, controls: false })
    expect(preview.get('.preview-chip').text()).toBe('Preview')
    for (const button of preview.findAll('.window-controls button')) {
      expect(button.attributes('aria-disabled')).toBe('true')
      expect(button.attributes('title')).toContain('browser owns this window')
    }

    // The other direction: a real window must not claim to be a preview, and
    // its controls must not be announced as dead.
    const real = mountBar({ preview: false, controls: true })
    expect(real.find('.preview-chip').exists()).toBe(false)
    for (const button of real.findAll('.window-controls button')) {
      expect(button.attributes('aria-disabled')).toBeUndefined()
      expect(button.attributes('title')).toBeUndefined()
    }
  })


  it('opens no dialog in preview, even with a transfer running', async () => {
    const call = vi.spyOn(api, 'windowAction').mockResolvedValue({ supported: true })
    const wrapper = mountBar({ preview: true, controls: false })
    const downloads = useDownloadsStore()
    downloads.jobs.value = [{ id: 1, rom_id: 2, name: 'Big Game', status: 'downloading' } as never]
    await wrapper.get('button[aria-label="Close"]').trigger('click')
    expect(wrapper.find('.close-confirm').exists()).toBe(false)
    expect(call).not.toHaveBeenCalled()
  })

  it('issues no request from any path when the controls cannot act', async () => {
    // Click, double-click and Enter, not just one button: the double-click on
    // the strip was a fourth caller with no capability check of its own.
    const call = vi.spyOn(api, 'windowAction').mockResolvedValue({ supported: true })
    const wrapper = mountBar({ preview: true, controls: false })
    await wrapper.get('button[aria-label="Close"]').trigger('click')
    await wrapper.get('button[aria-label="Minimize"]').trigger('click')
    await wrapper.get('.titlebar').trigger('dblclick')
    await wrapper.get('button[aria-label="Maximize"]').trigger('keydown', { key: 'Enter' })
    expect(call).not.toHaveBeenCalled()
  })

  it('announces why a control cannot act, and keeps the chip out of the tab order', () => {
    const preview = mountBar({ preview: true, controls: false })
    const note = preview.get('#no-window-note')
    expect(note.classes()).toContain('sr-only')
    expect(note.text()).toContain('browser owns this window')
    for (const button of preview.findAll('.window-controls button')) {
      expect(button.attributes('aria-describedby')).toBe('no-window-note')
    }
    // The chip is a label: a tab stop that announces "Preview" as a button
    // would be a fourth thing to explain.
    expect(preview.get('.preview-chip').attributes('tabindex')).toBeUndefined()
    expect(preview.get('.preview-chip').element.tagName).toBe('SPAN')
  })


  it('asks before closing over a job, and names the job', async () => {
    const call = vi.spyOn(api, 'windowAction').mockResolvedValue({ supported: true })
    const wrapper = mountBar()
    const downloads = useDownloadsStore()
    downloads.jobs.value = [{ id: 1, rom_id: 2, name: 'Big Game', status: 'downloading' } as never]
    await wrapper.get('button[aria-label="Close"]').trigger('click')
    expect(call).not.toHaveBeenCalled()
    expect(wrapper.get('.close-confirm').text()).toContain('A download is still running')
    await wrapper.findAll('.close-confirm button')[1].trigger('click')
    expect(call).toHaveBeenLastCalledWith('close')
  })

  it('keeps the drag region off every control', () => {
    const wrapper = mountBar()
    // A drag region over a control is a control nobody can click: the strip
    // carries the region and each interactive child opts out in CSS.
    expect(wrapper.get('.titlebar').attributes('data-drag-region')).toBeDefined()
    for (const node of wrapper.findAll('a, button')) {
      expect(node.attributes('data-no-drag'), node.text()).toBeDefined()
    }
  })

  describe('the close control has a not-closed state and a keyboard dialog (#386)', () => {
    beforeEach(() => {
      vi.useFakeTimers()
    })
    afterEach(() => {
      vi.useRealTimers()
      document.body.innerHTML = ''
    })

    it('holds the button disabled and busy for 1500 ms, then reports the window did not close', async () => {
      const call = vi.spyOn(api, 'windowAction').mockResolvedValue({ supported: true })
      const wrapper = mountBar()
      const close = wrapper.get('button[aria-label="Close"]')
      await close.trigger('click')
      expect(call).toHaveBeenCalledTimes(1)
      expect(call).toHaveBeenLastCalledWith('close')
      expect(close.attributes('disabled')).toBeDefined()
      expect(close.attributes('aria-busy')).toBe('true')
      vi.advanceTimersByTime(1499)
      await wrapper.vm.$nextTick()
      expect(close.attributes('disabled')).toBeDefined()
      vi.advanceTimersByTime(1)
      await wrapper.vm.$nextTick()
      await wrapper.vm.$nextTick()
      const button = wrapper.get('button[aria-label="Close"]')
      expect(button.attributes('disabled')).toBeUndefined()
      expect(button.attributes('aria-busy')).toBeUndefined()
      const alert = wrapper.get('[role="alert"]')
      expect(alert.text()).toBe('The window did not close. Try again.')
      expect(document.activeElement).toBe(button.element)
      wrapper.unmount()
    })

    it('uses the framed sentence when the shell has a system title bar, and clears the alert after 8 s', async () => {
      vi.spyOn(api, 'windowAction').mockResolvedValue({ supported: true })
      const wrapper = mountBar({ framed: true })
      await wrapper.get('button[aria-label="Close"]').trigger('click')
      vi.advanceTimersByTime(1500)
      await wrapper.vm.$nextTick()
      await wrapper.vm.$nextTick()
      expect(wrapper.get('[role="alert"]').text()).toBe(
        'The window did not close. Try again, or close it from the system title bar.',
      )
      vi.advanceTimersByTime(8000)
      await wrapper.vm.$nextTick()
      expect(wrapper.find('[role="alert"]').exists()).toBe(false)
      wrapper.unmount()
    })

    it('a second press while the alert is shown sends the request again and clears the alert', async () => {
      const call = vi.spyOn(api, 'windowAction').mockResolvedValue({ supported: true })
      const wrapper = mountBar()
      await wrapper.get('button[aria-label="Close"]').trigger('click')
      vi.advanceTimersByTime(1500)
      await wrapper.vm.$nextTick()
      await wrapper.vm.$nextTick()
      expect(wrapper.find('[role="alert"]').exists()).toBe(true)
      await wrapper.get('button[aria-label="Close"]').trigger('click')
      expect(call).toHaveBeenCalledTimes(2)
      expect(wrapper.find('[role="alert"]').exists()).toBe(false)
      expect(wrapper.get('button[aria-label="Close"]').attributes('aria-busy')).toBe('true')
      vi.advanceTimersByTime(1500)
      await wrapper.vm.$nextTick()
      await wrapper.vm.$nextTick()
      expect(wrapper.find('[role="alert"]').exists()).toBe(true)
      wrapper.unmount()
    })

    it('reports a shell that answers supported:false without waiting for the watchdog', async () => {
      vi.spyOn(api, 'windowAction').mockResolvedValue({ supported: false })
      const wrapper = mountBar()
      await wrapper.get('button[aria-label="Close"]').trigger('click')
      await wrapper.vm.$nextTick()
      await wrapper.vm.$nextTick()
      expect(wrapper.get('[role="alert"]').text()).toBe('The window did not close. Try again.')
      expect(wrapper.get('button[aria-label="Close"]').attributes('disabled')).toBeUndefined()
      wrapper.unmount()
    })

    it('focuses Keep running, dismisses on Escape with no request, and returns focus to Close', async () => {
      const call = vi.spyOn(api, 'windowAction').mockResolvedValue({ supported: true })
      const wrapper = mountBar()
      useDownloadsStore().jobs.value = [{ id: 1, rom_id: 2, name: 'Big Game', status: 'downloading' } as never]
      await wrapper.get('button[aria-label="Close"]').trigger('click')
      await wrapper.vm.$nextTick()
      await wrapper.vm.$nextTick()
      const dialog = wrapper.get('.close-confirm')
      expect(dialog.attributes('role')).toBe('alertdialog')
      expect(dialog.attributes('aria-modal')).toBe('true')
      expect(dialog.text()).toContain('A download is still running. Close anyway?')
      const keepRunning = wrapper.findAll('.close-confirm button')[0]
      expect(keepRunning.text()).toBe('Keep running')
      expect(document.activeElement).toBe(keepRunning.element)
      await dialog.trigger('keydown', { key: 'Escape' })
      await wrapper.vm.$nextTick()
      await wrapper.vm.$nextTick()
      expect(wrapper.find('.close-confirm').exists()).toBe(false)
      expect(call).not.toHaveBeenCalled()
      expect(document.activeElement).toBe(wrapper.get('button[aria-label="Close"]').element)
      wrapper.unmount()
    })

    it('sends no close request from the dialog confirm when controls cannot act', async () => {
      const call = vi.spyOn(api, 'windowAction').mockResolvedValue({ supported: true })
      const wrapper = mountBar({ controls: false })
      useDownloadsStore().jobs.value = [{ id: 1, rom_id: 2, name: 'Big Game', status: 'downloading' } as never]
      await wrapper.get('button[aria-label="Close"]').trigger('click')
      expect(wrapper.find('.close-confirm').exists()).toBe(false)
      expect(wrapper.find('#no-window-note').exists()).toBe(true)
      expect(call).not.toHaveBeenCalled()
      wrapper.unmount()
    })
  })
})
