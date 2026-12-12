/**
 * #279: the cabinet raised its first toast, and the desk toaster is sized for a
 * monitor in the same bottom band as the key legend.  The variant is a host
 * class plus four properties — position, size, dwell and stacking — not a
 * second notification system.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import { useToasts } from '@/composables/useToasts'
import ToastStack from '@/components/layout/ToastStack.vue'

const css = readFileSync(resolve(__dirname, '../src/kiosk/kiosk.css'), 'utf8')

function rule(selector: string): string {
  const start = css.indexOf(selector)
  expect(start, `no rule for ${selector}`).toBeGreaterThan(-1)
  const open = css.indexOf('{', start)
  return css.slice(open + 1, css.indexOf('}', open))
}

describe('cabinet toast variant', () => {
  it('is sized and placed for ten feet, above the legend band', () => {
    const host = rule('.toasts.cabinet {')
    const font = Number(/font-size:\s*([\d.]+)px/.exec(rule('.toasts.cabinet .toast'))?.[1])
    expect(font).toBeGreaterThanOrEqual(22)
    // The desk toaster sits at 26px and the legend occupies 14-32px, so a
    // bottom offset at or below 32 puts the toast on top of the map.
    const bottom = Number(/bottom:\s*([\d.]+)px/.exec(host)?.[1])
    expect(bottom).toBeGreaterThan(40)
    expect(/width:\s*min\(60vw/.test(host)).toBe(true)
  })

  it('shows one toast at a time on the cabinet and all of them on the desk', async () => {
    const { entries, dismiss } = useToasts()
    entries.value.forEach((entry) => dismiss(entry.id))
    const cabinet = mount(ToastStack, { props: { variant: 'cabinet' }, attachTo: document.body })
    const desk = mount(ToastStack, { props: { variant: 'desk' }, attachTo: document.body })
    const { toast } = useToasts()
    toast('one', 'good', 0)
    toast('two', 'good', 0)
    await cabinet.vm.$nextTick()
    await desk.vm.$nextTick()
    // Two stacked toasts cover the shelf heading on a ten-foot screen.
    // Teleported to <body>, so read the document rather than the wrapper.
    const cabinetHost = document.querySelector('.toasts.cabinet') as HTMLElement
    const deskHost = document.querySelector('.toasts.desk') as HTMLElement
    expect(cabinetHost.querySelectorAll('.toast')).toHaveLength(1)
    expect(cabinetHost.textContent).toContain('two')
    expect(deskHost.querySelectorAll('.toast')).toHaveLength(2)
    cabinet.unmount()
    desk.unmount()
    entries.value.forEach((entry) => dismiss(entry.id))
  })
})
