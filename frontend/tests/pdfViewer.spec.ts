import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'

// The viewer's one rule: a page is fitted to the width of the panel, and only a
// width change may repaint it. Its own canvas grows the box it measures, so a
// viewer that repaints on every entry resizes itself forever.
const { getPage, observers } = vi.hoisted(() => ({
  getPage: vi.fn(),
  observers: [] as Array<{ callback: (entries: unknown[], observer: unknown) => void; targets: unknown[] }>,
}))

vi.mock('pdfjs-dist', () => ({
  GlobalWorkerOptions: {},
  getDocument: () => ({
    promise: Promise.resolve({ numPages: 36, getPage: (number: number) => getPage(number) }),
    destroy: () => Promise.resolve(),
  }),
}))

import PdfViewer from '@/components/game/PdfViewer.vue'

// happy-dom has no layout, so the panel's width is what this file says it is.
let stageWidth = 600
const widthDescriptor = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'clientWidth')

class FakeResizeObserver {
  callback: (entries: unknown[], observer: unknown) => void
  targets: unknown[] = []

  constructor(callback: (entries: unknown[], observer: unknown) => void) {
    this.callback = callback
    observers.push(this)
  }

  observe(target: unknown): void {
    this.targets.push(target)
  }

  disconnect(): void {
    this.targets = []
  }

  unobserve(): void {}
}

function page() {
  return {
    getViewport: ({ scale }: { scale: number }) => ({ width: 600 * scale, height: 800 * scale }),
    render: () => ({ promise: Promise.resolve(), cancel: () => {} }),
  }
}

/** One ResizeObserver notification of the given content width. */
function notify(width: number): void {
  const observer = observers[observers.length - 1]!
  observer.callback([{ contentBoxSize: [{ inlineSize: width }], contentRect: { width } }], observer)
}

async function mountViewer() {
  vi.stubGlobal('ResizeObserver', FakeResizeObserver)
  const wrapper = mount(PdfViewer, { props: { url: '/api/media/7/asset?path=manual.pdf' } })
  // The first page is fitted once the document loads; wait for its canvas.
  await vi.waitFor(() => expect(wrapper.get('.pdf-stage canvas').element.getAttribute('width')).toBeTruthy())
  return wrapper
}

describe('the manual viewer', () => {
  beforeEach(() => {
    observers.length = 0
    stageWidth = 600
    Object.defineProperty(HTMLElement.prototype, 'clientWidth', {
      configurable: true,
      get() {
        return stageWidth
      },
    })
  })

  afterEach(() => {
    if (widthDescriptor) Object.defineProperty(HTMLElement.prototype, 'clientWidth', widthDescriptor)
    vi.unstubAllGlobals()
  })

  it('fits the page to the width of the panel', async () => {
    getPage.mockImplementation(async () => page())
    const wrapper = await mountViewer()
    const canvas = wrapper.get('.pdf-stage canvas').element as HTMLCanvasElement
    expect(canvas.style.width).toBe('600px')
    // 600 wide over a 600x800 page at devicePixelRatio 1.
    expect(canvas.style.height).toBe('800px')
  })

  it('repaints for a narrower panel but not for its own taller canvas', async () => {
    getPage.mockClear()
    getPage.mockImplementation(async () => page())
    const wrapper = await mountViewer()
    const draws = getPage.mock.calls.length
    expect(observers.length).toBe(1)

    // The canvas the viewer just sized is what makes the box taller; that
    // notification must not start another render.
    notify(600)
    await new Promise((resolve) => setTimeout(resolve, 260))
    expect(getPage.mock.calls.length).toBe(draws)

    stageWidth = 420
    notify(420)
    await new Promise((resolve) => setTimeout(resolve, 260))
    expect(getPage.mock.calls.length).toBe(draws + 1)
    expect((wrapper.get('.pdf-stage canvas').element as HTMLCanvasElement).style.width).toBe('420px')
  })
})
