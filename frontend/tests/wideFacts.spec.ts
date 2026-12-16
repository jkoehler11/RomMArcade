/**
 * #479: long-value facts span two grid columns (`.fact.wide`) and carry the
 * full value in `title`, so a path or URL no longer breaks mid-token in a
 * 190px tile.  jsdom has no layout; the declaration and its fallback are
 * gated here and the rendered one-line measurement is owed to the browser.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { mount, type DOMWrapper } from '@vue/test-utils'
import { ref } from 'vue'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const state = vi.hoisted(() => ({ status: null as unknown as { value: Record<string, unknown> } }))

vi.mock('@/composables/useStatus', () => ({ useStatusStore: () => ({ status: state.status }) }))
vi.mock('@/composables/useToasts', () => ({ useToasts: () => ({ toast: () => {} }) }))
vi.mock('@/api/client', () => ({ api: { log: async () => ({ lines: [] }) } }))

import AboutSettings from '@/components/settings/AboutSettings.vue'

function mountAbout() {
  return mount(AboutSettings, {
    global: { stubs: { UpdateCard: true, Dialog: true } },
  })
}

describe('wide facts (#479)', () => {
  beforeEach(() => {
    state.status = ref({ product: 'RomMArcade', version: '0.21.14', tagline: '' })
  })

  it('marks About Server and Data wide with the full value as title', () => {
    const url = 'http://192.168.86.30:7676'
    const dataDir = 'C:\\Users\\build\\AppData\\Local\\RomMArcade'
    state.status = ref({
      product: 'RomMArcade',
      version: '0.21.14',
      tagline: '',
      server: { url },
      data_dir: dataDir,
    })

    const wrapper = mountAbout()
    const facts = wrapper.findAll('.fact')
    const fact = (label: string) => facts.find((node: DOMWrapper<Element>) => node.find('.k').text() === label)!

    expect(fact('Server').classes()).toContain('wide')
    expect(fact('Server').find('.v').attributes('title')).toBe(url)
    expect(fact('Data').classes()).toContain('wide')
    expect(fact('Data').find('.v').attributes('title')).toBe(dataDir)
    expect(fact('Data').find('.v').text()).toBe(dataDir)
    expect(fact('Version').classes()).not.toContain('wide')
    expect(fact('Emulators').classes()).not.toContain('wide')
  })

  it('leaves no title behind when the payload carries no value', () => {
    const wrapper = mountAbout()
    const data = wrapper.findAll('.fact').find((node: DOMWrapper<Element>) => node.find('.k').text() === 'Data')!

    expect(data.find('.v').attributes('title')).toBeUndefined()
    expect(data.find('.v').text()).toBe('—')
  })

  it('gates the wide declaration and its narrow fallback in the stylesheet', () => {
    const css = readFileSync(resolve(process.cwd(), 'src/assets/arcade.css'), 'utf8')
    expect(css).toMatch(/\.fact\.wide\s*\{\s*grid-column:\s*span 2;\s*\}/)
    expect(css).toMatch(/\.fact\.wide\s*\{\s*grid-column:\s*span 1;\s*\}/)
    expect(css).toMatch(/\.fact \.v\s*\{[^}]*overflow-wrap:\s*anywhere/)
  })

  it('lays About out as a fixed 2-up that collapses to one column under 620px (#485)', () => {
    const css = readFileSync(resolve(process.cwd(), 'src/assets/arcade.css'), 'utf8')
    expect(css).toMatch(/\.about-settings \.facts\s*\{\s*grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\);\s*\}/)
    expect(css).toMatch(/\.about-settings \.fact\.wide\s*\{\s*grid-column:\s*auto;\s*\}/)
    const narrow = css.match(/@media \(max-width: 620px\) \{([\s\S]*?)\n\}/)
    expect(narrow?.[1]).toBeTruthy()
    expect(narrow![1]).toMatch(/\.about-settings \.facts\s*\{\s*grid-template-columns:\s*minmax\(0,\s*1fr\);\s*\}/)
  })

  it('applies fact wide and title to every Emulators and Setup root tile', () => {
    const files = [
      {
        file: 'src/views/EmulatorsView.vue',
        roots: ['roms_root', 'bios_root', 'saves_root', 'states_root', 'tools_root'],
      },
      {
        file: 'src/views/SetupView.vue',
        roots: ['roms_root', 'bios_root', 'saves_root', 'states_root'],
      },
    ]
    for (const { file, roots } of files) {
      const source = readFileSync(resolve(process.cwd(), file), 'utf8')
      expect(source, file).not.toMatch(/class="fact"/)
      expect(source.match(/class="fact wide"/g)?.length, file).toBe(roots.length)
      for (const root of roots) {
        expect(source, `${file} ${root} title`).toContain(`:title="layout.${root}"`)
      }
    }
  })
})
