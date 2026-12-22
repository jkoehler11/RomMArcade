/** A game's tabs are one page, and changing them starts at the tab bar. */
import { afterEach, describe, expect, it } from 'vitest'
import { pageKey, router } from '@/router'
import { scrollPageToElement, setPageScroller } from '@/lib/pageScroll'

function box(top: number): HTMLElement {
  const el = document.createElement('div')
  el.getBoundingClientRect = () => ({ top }) as DOMRect
  return el
}

describe('game tabs', () => {
  afterEach(() => setPageScroller(null))

  it('keep the page across tabs, and make a new one for another game', () => {
    const key = (path: string) => pageKey(router.resolve(path) as never)
    expect(key('/game/100/saves')).toBe(key('/game/100'))
    expect(key('/game/100/media/screenshots')).toBe(key('/game/100'))
    expect(key('/game/101')).not.toBe(key('/game/100'))
    expect(key('/settings/about')).not.toBe(key('/settings/server'))
  })

  it('leave the scroll to the game page, and reset it for any other page', async () => {
    const page = box(0)
    setPageScroller(page)
    const behavior = router.options.scrollBehavior!
    page.scrollTop = 900
    await behavior(router.resolve('/game/100/saves') as never, router.resolve('/game/100') as never, null)
    expect(page.scrollTop).toBe(900)
    await behavior(router.resolve('/game/101') as never, router.resolve('/game/100') as never, null)
    expect(page.scrollTop).toBe(0)
  })

  it('put an element just under the bar, from above or below', () => {
    const page = box(40)
    setPageScroller(page)
    page.scrollTop = 100
    scrollPageToElement(box(640), 52)
    expect(page.scrollTop).toBe(648)
    scrollPageToElement(box(-160), 52)
    expect(page.scrollTop).toBe(396)
  })
})
