/**
 * What lasts between starts is in a file of the app's, not in the webview's
 * storage: that one is empty whenever the app's server is on another port.
 */
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'

const save = vi.hoisted(() => vi.fn())
vi.mock('@/api/client', () => ({ api: { savePageSettings: save } }))

import { kept, startKept, useKept } from '@/lib/kept'

/** The page as the app's server sends it: `null` while there is no file. */
function serve(file: Record<string, string> | null): void {
  document.getElementById('kept')?.remove()
  const script = document.createElement('script')
  script.type = 'application/json'
  script.id = 'kept'
  script.textContent = JSON.stringify(file)
  document.body.append(script)
  startKept()
}

const settle = () => new Promise((resolve) => setTimeout(resolve))

beforeEach(() => {
  localStorage.clear()
  save.mockReset().mockResolvedValue({ ok: true })
  startKept()
})

describe('kept settings', () => {
  it('start with what the page was served with, on any port', () => {
    localStorage.setItem('rommarcade.sort', 'left here by another start')
    localStorage.setItem('rommarcade.pinned', '[1]')
    localStorage.setItem('someone.else', 'x')
    serve({ 'rommarcade.pinned': '[1,2]' })
    expect(useKept<number[]>('rommarcade.pinned', []).value).toEqual([1, 2])
    expect(kept.getItem('rommarcade.sort')).toBeNull()
    expect(localStorage.getItem('someone.else')).toBe('x')
    expect(save).not.toHaveBeenCalled()
  })

  it('begin a missing file with what this address has', async () => {
    localStorage.setItem('rommarcade.pinned', '[1]')
    localStorage.setItem('rommarcade:hidden-transfers', '["a"]')
    localStorage.setItem('someone.else', 'x')
    serve(null)
    await settle()
    expect(save.mock.calls).toEqual([[{ 'rommarcade.pinned': '[1]', 'rommarcade:hidden-transfers': '["a"]' }]])
    expect(kept.getItem('rommarcade.pinned')).toBe('[1]')
  })

  it('save a change, and a removal as null', async () => {
    serve({ 'rommarcade.pinned': '[1]', 'rommarcade.appTheme': '{}' })
    const pins = useKept<number[]>('rommarcade.pinned', [])
    pins.value = [1, 2]
    await nextTick()
    kept.removeItem('rommarcade.appTheme')
    await settle()
    expect(Object.assign({}, ...save.mock.calls.map(([batch]) => batch)))
      .toEqual({ 'rommarcade.pinned': '[1,2]', 'rommarcade.appTheme': null })
    expect(localStorage.getItem('rommarcade.pinned')).toBe('[1,2]')
  })

  it('save one after the other, the newest value last', async () => {
    serve({})
    let answer = (): void => {}
    save.mockImplementationOnce(() => new Promise<void>((resolve) => { answer = resolve }))
    kept.setItem('rommarcade.player.volume', '0.1')
    await settle()
    kept.setItem('rommarcade.player.volume', '0.2')
    kept.setItem('rommarcade.player.volume', '0.3')
    await settle()
    expect(save).toHaveBeenCalledTimes(1)
    answer()
    await settle()
    expect(save.mock.calls).toEqual([
      [{ 'rommarcade.player.volume': '0.1' }],
      [{ 'rommarcade.player.volume': '0.3' }],
    ])
  })

  it('send a refused change along with the next one', async () => {
    serve({})
    save.mockRejectedValueOnce(new Error('locked'))
    kept.setItem('rommarcade.pinned', '[1]')
    await settle()
    expect(save).toHaveBeenCalledTimes(1)
    kept.setItem('rommarcade.sort', '{}')
    await settle()
    expect(save).toHaveBeenLastCalledWith({ 'rommarcade.pinned': '[1]', 'rommarcade.sort': '{}' })
  })

  it('never save from a page the server did not send, which knows only defaults', async () => {
    useKept<number[]>('rommarcade.pinned', [])
    kept.setItem('rommarcade.sort', '{}')
    await settle()
    expect(save).not.toHaveBeenCalled()
    expect(localStorage.getItem('rommarcade.sort')).toBe('{}')
  })

  it('are the only use of localStorage', () => {
    const root = join(process.cwd(), 'src')
    const users = readdirSync(root, { recursive: true, encoding: 'utf8' })
      .filter((name) => /\.(ts|vue)$/.test(name))
      .filter((name) => /\blocalStorage\s*[.[]|useLocalStorage/.test(readFileSync(join(root, name), 'utf8')))
    expect(users).toEqual([join('lib', 'kept.ts')])
  })
})
