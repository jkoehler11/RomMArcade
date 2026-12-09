import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'

/**
 * The upload row used to stop at 99% for as long as the service took to hand
 * the chunks to RomM (minutes for a big ROM), because the browser's progress
 * bar belonged to a different, much shorter transfer. These tests pin the
 * hand-off: 100% the moment the body leaves the browser, then a separate
 * "processing" state until RomM answers.
 */

const invalidateQueries = vi.fn()

vi.mock('@tanstack/vue-query', () => ({
  useQueryClient: () => ({ invalidateQueries }),
}))

vi.mock('@/composables/useToasts', () => ({
  toast: vi.fn(),
}))

const checkUpload = vi.fn()
const scanTask = vi.fn()
vi.mock('@/api/client', () => ({
  api: {
    checkUpload: (...args: unknown[]) => checkUpload(...args),
    scanTask: (...args: unknown[]) => scanTask(...args),
  },
}))

type Listener = (event?: unknown) => void

/** The slice of XMLHttpRequest the store uses, with its timing driven by hand. */
class FakeRequest {
  static last: FakeRequest | null = null
  upload = { listeners: new Map<string, Listener[]>() }
  listeners = new Map<string, Listener[]>()
  status = 200
  responseText = '{}'
  body: unknown = null
  aborted = false

  constructor() {
    FakeRequest.last = this
  }

  open(): void {}
  setRequestHeader(): void {}

  addEventListener(name: string, fn: Listener): void {
    const list = this.listeners.get(name) || []
    list.push(fn)
    this.listeners.set(name, list)
  }

  send(body: unknown): void {
    this.body = body
  }

  abort(): void {
    this.aborted = true
    this.fire(this.listeners, 'abort')
  }

  fire(map: Map<string, Listener[]>, name: string): void {
    for (const fn of map.get(name) || []) fn()
  }

  progress(loaded: number, total: number): void {
    for (const fn of this.upload.listeners.get('progress') || []) {
      ;(fn as unknown as (event: unknown) => void)({ lengthComputable: true, loaded, total })
    }
  }

  finishBody(): void {
    this.fire(this.upload.listeners, 'load')
  }

  answer(payload: Record<string, unknown>): void {
    this.responseText = JSON.stringify(payload)
    this.fire(this.listeners, 'load')
  }
}

function installFakeXhr(): void {
  ;(globalThis as unknown as { XMLHttpRequest: unknown }).XMLHttpRequest = function XMLHttpRequest(
    this: Record<string, unknown>,
  ) {
    const request = new FakeRequest()
    ;(request.upload as unknown as { addEventListener: (name: string, fn: Listener) => void }).addEventListener = (
      name: string,
      fn: Listener,
    ) => {
      const list = request.upload.listeners.get(name) || []
      list.push(fn)
      request.upload.listeners.set(name, list)
    }
    return request
  }
}

const platform = {
  id: 1,
  name: 'Nintendo Switch',
  slug: 'switch',
  fs_slug: 'switch',
  display_name: 'Nintendo Switch',
} as never

type UploadItemLike = {
  state: string
  percent: number
  message: string
  speed: number
}

async function startUpload(): Promise<{ item: UploadItemLike; running: Promise<unknown> }> {
  const { useUploadsStore } = await import('@/composables/useUploads')
  const store = useUploadsStore()
  store.items.value = []
  const file = new File(['x'.repeat(1024)], 'The Legend of Zelda - Breath of the Wild (USA) (En,Fr,De,Es,It).nsp')
  const queue = store.queueFor(platform, [file])
  const running = store.uploadAll(queue, platform)
  // Let checkUpload resolve so the body is actually being sent.
  await vi.waitFor(() => expect(FakeRequest.last?.body).toBeTruthy())
  return { item: queue[0] as unknown as UploadItemLike, running }
}

describe('upload progress hand-off', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    FakeRequest.last = null
    checkUpload.mockResolvedValue({ exists: false })
    scanTask.mockResolvedValue({ task: { status: 'finished' } })
    installFakeXhr()
  })

  it('shows 100% and a processing state while RomM assembles the file', async () => {
    const { item, running } = await startUpload()
    expect(item.state).toBe('uploading')

    const request = FakeRequest.last!
    request.progress(512, 1024)
    expect(Math.round(item.percent)).toBe(50)

    request.progress(1024, 1024)
    request.finishBody()

    expect(item.state).toBe('processing')
    expect(item.percent).toBe(100)
    expect(item.message).toContain('still processing')

    // RomM answers and the row moves on to its scan.
    request.answer({ scan_task: 'task-1' })
    await running
    expect(item.state).toBe('done')
  })

  it('never leaves the bar at 99% once every byte is sent', async () => {
    const { item, running } = await startUpload()
    const request = FakeRequest.last!

    request.progress(1015, 1024)
    expect(Math.round(item.percent)).toBe(99)
    request.finishBody()
    expect(item.percent).toBe(100)

    request.answer({})
    await running
  })

  it('reports a failed response after the body was sent as an error, not as processing', async () => {
    const { item, running } = await startUpload()
    const request = FakeRequest.last!

    request.progress(1024, 1024)
    request.finishBody()
    expect(item.state).toBe('processing')

    request.status = 502
    request.responseText = JSON.stringify({ error: 'RomM refused the upload.' })
    request.fire(request.listeners, 'load')
    await running
    expect(item.state).toBe('error')
    expect(item.message).toContain('RomM refused')
  })
})

/**
 * A closed window used to erase whatever was mid-upload: the bytes lived in a
 * File handle the page owned.  The row now survives as a reminder, with what
 * was sent, and one click hands the platform back.
 */
describe('uploads interrupted by a restart', () => {
  const KEY = 'rommarcade:pending-uploads'

  beforeEach(() => {
    vi.clearAllMocks()
    checkUpload.mockResolvedValue({ exists: false })
    scanTask.mockResolvedValue({ task: { status: 'finished' } })
    installFakeXhr()
    localStorage.clear()
  })

  async function freshStore() {
    vi.resetModules()
    const { useUploadsStore } = await import('@/composables/useUploads')
    return useUploadsStore()
  }

  it('come back as an interrupted row that says how far it got', async () => {
    localStorage.setItem(KEY, JSON.stringify([{
      id: 'up-old', name: 'Chrono Trigger.sfc', size: 4000, sent: 1500,
      platform: 'snes', platformLabel: 'SNES', startedAt: 1,
    }]))
    const store = await freshStore()
    const row = store.items.value[0]
    expect(row.state).toBe('interrupted')
    expect(row.name).toBe('Chrono Trigger.sfc')
    expect(row.percent).toBeCloseTo(37.5, 1)
    expect(row.sent).toBe(1500)
  })

  it('are cleared once the file is added again', async () => {
    localStorage.setItem(KEY, JSON.stringify([{
      id: 'up-old', name: 'Game.sfc', size: 10, sent: 2,
      platform: 'snes', platformLabel: 'SNES', startedAt: 1,
    }]))
    const store = await freshStore()
    expect(store.forget(store.items.value[0])).toBe('snes')
    expect(store.items.value).toHaveLength(0)
    await nextTick()
    expect(JSON.parse(localStorage.getItem(KEY) || '[]')).toEqual([])
  })

  it('do not remember a finished upload', async () => {
    const store = await freshStore()
    const queue = store.queueFor(platform, [new File(['x'], 'Game.sfc')])
    await nextTick()
    expect(JSON.parse(localStorage.getItem(KEY) || '[]')).toHaveLength(1)
    queue[0].state = 'done'
    await nextTick()
    expect(JSON.parse(localStorage.getItem(KEY) || '[]')).toEqual([])
  })
})
