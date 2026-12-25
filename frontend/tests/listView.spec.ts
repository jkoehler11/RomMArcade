import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import { mount } from '@vue/test-utils'
import type { Rom } from '@/api/types'
import { TRACK_PX, listColumns, listGridTemplate, listMinWidth } from '@/lib/listColumns'
import { columnSort, nextColumnSort, sortChoice } from '@/lib/sort'

const h = vi.hoisted(() => ({
  push: vi.fn(async () => {}),
  setFavorite: vi.fn(async () => true),
  menuPointer: vi.fn(),
  menuButton: vi.fn(),
}))

vi.mock('vue-router', async (importOriginal) => {
  const actual = await importOriginal<typeof import('vue-router')>()
  return {
    ...actual,
    useRouter: () => ({ push: h.push }),
  }
})
vi.mock('@/composables/useRomWrites', () => ({
  useRomWrites: () => ({ setFavorite: h.setFavorite }),
}))
vi.mock('@/composables/useGameMenu', () => ({
  useGameMenu: () => ({ openFromPointer: h.menuPointer, openFromButton: h.menuButton }),
}))

import GameGrid from '@/components/rom/GameGrid.vue'
import GameRow from '@/components/rom/GameRow.vue'

const ROUTER_LINK = {
  props: ['to'],
  template: '<a :href="to"><slot /></a>',
}

function rom(over: Partial<Rom> = {}): Rom {
  return {
    id: 180,
    name: '~Hack~ Destiny of an Emperor 2.0',
    fs_name: 'DoaE 2.0.7z',
    platform_name: 'Nintendo Entertainment System',
    platform_fs_slug: 'nes',
    size: 2_097_152,
    created_at: '2026-02-14T12:00:00Z',
    first_release_date: Date.UTC(1995, 7, 11),
    average_rating: 8.4,
    hltb_main_story: 72000,
    languages: ['English', 'Japanese', 'French', 'German'],
    regions: [],
    ...over,
  }
}

describe('list columns', () => {
  it('is RomM gallery list column order', () => {
    expect(listColumns().map((col) => col.label)).toEqual([
      'Title', 'Platform', 'Size', 'Added', 'Released', 'Rating', 'Length',
      'Languages', 'Regions', '',
    ])
  })

  it('drops the platform column on a single-platform shelf', () => {
    expect(listColumns(false).map((col) => col.label)).not.toContain('Platform')
    expect(listGridTemplate(true)).toContain('150px')
    expect(listGridTemplate(false)).not.toContain('150px')
    expect(listMinWidth(false)).toBeLessThan(listMinWidth(true))
  })

  it('fits every sortable label, gap, arrow and slack in its track', () => {
    // Measured in headless Chromium against the real stylesheet at 11px mono
    // with .1em tracking: a 6-glyph uppercase label is 46.3 px and the
    // direction glyph is 6.63 px.  The budget leaves 6 px slack so neither
    // direction clips the arrow (asc and desc share the same track).
    const MONO_CHAR_PX = 7.7
    const SORT_GAP_PX = 4
    const SORT_ARROW_PX = 7
    const SORT_SLACK_PX = 6
    const sortable = listColumns().filter((col) => col.sortable)
    expect(sortable).toHaveLength(7)
    for (const col of sortable) {
      const natural = col.label.length * MONO_CHAR_PX
      const needed = natural + SORT_GAP_PX + SORT_ARROW_PX + SORT_SLACK_PX
      expect(TRACK_PX[col.key], col.label).toBeGreaterThanOrEqual(needed)
    }
  })

  it('keeps the stylesheet fallback template in step with the column config', () => {
    const css = readFileSync(resolve(process.cwd(), 'src/assets/arcade.css'), 'utf8')
    expect(css).toContain(`--list-cols: ${listGridTemplate(true)};`)
  })
})

describe('list view stylesheet rules jsdom cannot lay out', () => {
  const css = readFileSync(resolve(process.cwd(), 'src/assets/arcade.css'), 'utf8')

  it('sticks the actions column to the right with an opaque shared row background', () => {
    expect(css).toMatch(/\.game-row \.row-actions \{[^}]*position: sticky; right: 0;/)
    expect(css).toMatch(/\.game-list-head-cell:last-child \{[^}]*position: sticky; right: 0;/)
    expect(css).toMatch(/--row-bg: var\(--panel\);/)
    expect(css).toMatch(/--row-bg: color-mix\(in srgb, var\(--panel-2\) 55%, var\(--panel\)\);/)
  })

  it('rings the sort header and row icon buttons on keyboard focus', () => {
    expect(css).toMatch(/\.head-sort:focus-visible \{[^}]*box-shadow: inset 0 0 0 1\.5px var\(--cyan\);/)
    expect(css).toMatch(/\.row-icon-btn:focus-visible \{[^}]*box-shadow: inset 0 0 0 1\.5px var\(--cyan\);/)
  })

  it('ellipsizes a pill and leaves the overflow chip unsquashed', () => {
    expect(css).toMatch(/\.row-pill \{[^}]*flex: 0 1 auto; min-width: 0;[^}]*text-overflow: ellipsis;/)
    expect(css).toMatch(/\.row-pill\.more \{ flex: none;/)
  })
})

describe('header sorting', () => {
  it('toggles a column between ascending and descending', () => {
    expect(nextColumnSort('', 'name')).toBe('name')
    expect(nextColumnSort('name', 'name')).toBe('name_desc')
    expect(nextColumnSort('name_desc', 'name')).toBe('name')
    expect(columnSort('name_desc', 'name')).toBe('desc')
    expect(columnSort('size', 'name')).toBeNull()
  })

  it('starts numeric metadata columns on their useful direction', () => {
    expect(nextColumnSort('', 'first_release_date')).toBe('released')
    expect(nextColumnSort('', 'average_rating')).toBe('rating')
    expect(nextColumnSort('', 'hltb_main_story')).toBe('length')
    expect(nextColumnSort('', 'fs_size_bytes')).toBe('size')
    expect(nextColumnSort('', 'created_at')).toBe('newest')
    expect(nextColumnSort('', 'platform_id')).toBe('platform')
  })

  it('folds direction variants onto the sort picker option', () => {
    expect(sortChoice('name_desc')).toBe('name')
    expect(sortChoice('oldest')).toBe('newest')
    expect(sortChoice('size_asc')).toBe('size')
    expect(sortChoice('released')).toBe('released')
    expect(sortChoice('rating_asc')).toBe('rating')
    expect(sortChoice('length')).toBe('length')
  })
})

describe('GameGrid list mode', () => {
  function mountGrid(props: Record<string, unknown> = {}) {
    return mount(GameGrid, {
      props: {
        roms: [rom()],
        mode: 'list',
        showPlay: false,
        sort: 'name',
        sortable: true,
        ...props,
      },
      global: {
        stubs: {
          RouterLink: ROUTER_LINK,
          GameRow: {
            name: 'GameRow',
            props: ['rom', 'showPlay', 'showPlatform', 'playedAt'],
            template: '<div class="row-stub" :data-rom="rom.id" />',
          },
          GameCard: true,
        },
      },
    })
  }

  it('draws one table header with every column and a sort button per sortable column', async () => {
    const wrapper = mountGrid()
    const table = wrapper.get('.game-list-inner')
    expect(table.attributes('role')).toBe('table')
    expect(table.get('.game-list-head').attributes('role')).toBe('row')
    const headers = wrapper.findAll('.game-list-head-cell')
    expect(headers.map((head) => head.text().replace(/[↑↓]/g, '').trim())).toEqual([
      'Title', 'Platform', 'Size', 'Added', 'Released', 'Rating', 'Length',
      'Languages', 'Regions', '',
    ])
    expect(headers.every((head) => head.attributes('role') === 'columnheader')).toBe(true)
    // Languages and Regions are display-only in RomM as well.
    expect(wrapper.findAll('.head-sort')).toHaveLength(7)
    expect(headers[0]!.attributes('aria-sort')).toBe('ascending')
    expect(wrapper.get('.head-sort').text()).toContain('↑')
  })

  it('emits the next server sort key when a header is pressed', async () => {
    const wrapper = mountGrid({ sort: 'name' })
    const released = wrapper.findAll('.head-sort').find((button) => button.text().includes('Released'))!
    await released.trigger('click')
    expect(wrapper.emitted('update:sort')?.at(-1)).toEqual(['released'])

    const name = wrapper.findAll('.head-sort')[0]!
    await name.trigger('click')
    expect(wrapper.emitted('update:sort')?.at(-1)).toEqual(['name_desc'])
  })

  it('keeps plain labels when the shelf owns its order', () => {
    const wrapper = mountGrid({ sortable: false })
    expect(wrapper.findAll('.head-sort')).toHaveLength(0)
    expect(wrapper.findAll('.game-list-head-cell').map((head) => head.text().trim())).toContain('Title')
  })

  it('drops the platform column from the header and passes it to rows', () => {
    const wrapper = mountGrid({ showPlatform: false })
    expect(wrapper.findAll('.game-list-head-cell').map((head) => head.text().replace(/[↑↓]/g, '').trim()))
      .not.toContain('Platform')
    expect(wrapper.find('.row-stub').exists()).toBe(true)
    expect(wrapper.getComponent({ name: 'GameRow' }).props('showPlatform')).toBe(false)
  })
})

describe('GameRow list row', () => {
  function mountRow(over: Partial<Rom> = {}, props: Record<string, unknown> = {}) {
    return mount(GameRow, {
      props: { rom: rom(over), showPlay: false, ...props },
      global: {
        stubs: {
          RouterLink: ROUTER_LINK,
          CoverImage: {
            props: ['rom'],
            template: '<div class="cover row-cover"><slot /></div>',
          },
          PlatformNameIcon: true,
          PlayControl: true,
        },
      },
    })
  }

  beforeEach(() => {
    vi.clearAllMocks()
    h.setFavorite.mockResolvedValue(true)
  })

  it('renders the RomM columns: name, file, platform, size, added, released, rating, length, pills', () => {
    const wrapper = mountRow()
    expect(wrapper.get('.game-name').text()).toBe('~Hack~ Destiny of an Emperor 2.0')
    expect(wrapper.get('.row-filename').text()).toBe('DoaE 2.0.7z')
    expect(wrapper.get('.row-platform').text()).toContain('Nintendo Entertainment System')
    expect(wrapper.findAll('.row-num').map((cell) => cell.text()))
      .toEqual([expect.stringMatching(/2\s*MB/), expect.stringMatching(/2026/),
        expect.stringMatching(/1995/), '8.4', '20h'])
    // One language shows, the rest is the +N overflow pill; the full list is
    // the group's accessible name, and the visual pills stay out of the tree.
    const pills = wrapper.findAll('.row-pill').map((pill) => pill.text())
    expect(pills).toEqual(['English', '+3'])
    const group = wrapper.get('.row-pills')
    expect(group.attributes('title')).toBe('English, Japanese, French, German')
    expect(group.attributes('aria-label')).toBe('Languages: English, Japanese, French, German')
    expect(wrapper.findAll('.row-pill').every((pill) => pill.attributes('aria-hidden') === 'true')).toBe(true)
  })

  it('writes an em dash where RomM has no metadata and leaves regions blank', () => {
    const wrapper = mountRow({
      first_release_date: null,
      average_rating: null,
      hltb_main_story: null,
      languages: [],
      regions: [],
    })
    expect(wrapper.findAll('.row-num').map((cell) => cell.text())).toEqual([
      expect.stringMatching(/2\s*MB/), expect.stringMatching(/2026/), '—', '—', '—',
    ])
    expect(wrapper.findAll('.row-pills')).toHaveLength(0)
  })

  it('moves installed state onto the cover and playedAt onto the filename line', () => {
    const playedAt = new Date(Date.now() - 2 * 86_400_000).toISOString()
    const wrapper = mountRow({ installed: { rom_id: 180, name: 'DoaE' } as never }, { playedAt })
    const chip = wrapper.get('.row-cover-state')
    expect(chip.attributes('aria-label')).toBe('Installed')
    expect(wrapper.get('.game-name').text()).toBe('~Hack~ Destiny of an Emperor 2.0')
    expect(wrapper.find('.game-name .row-badge').exists()).toBe(false)
    expect(wrapper.find('.row-title .row-badge').exists()).toBe(false)
    expect(wrapper.get('.row-filename').text()).toBe('DoaE 2.0.7z')
    expect(wrapper.get('.row-played').text()).toContain('2d ago')
  })

  it('names every region in the accessible label while pill text stays visual', () => {
    const wrapper = mountRow({ regions: ['United Kingdom', 'South Korea', 'Brazil'] })
    const group = wrapper.findAll('.row-pills').find((node) => node.attributes('aria-label')?.startsWith('Regions:'))!
    expect(group.attributes('aria-label')).toBe('Regions: United Kingdom, South Korea, Brazil')
    expect(group.findAll('.row-pill').map((pill) => pill.text())).toEqual(['United Kingdom', '+2'])
    expect(group.findAll('.row-pill').every((pill) => pill.attributes('aria-hidden') === 'true')).toBe(true)
  })

  it('exposes the row as table cells and the title as the keyboard link', async () => {
    const wrapper = mountRow()
    const article = wrapper.get('article')
    expect(article.attributes('role')).toBe('row')
    expect(article.attributes('tabindex')).toBeUndefined()
    expect(article.attributes('aria-label')).toBeUndefined()
    expect(wrapper.get('.row-title').attributes('role')).toBe('rowheader')
    const link = wrapper.get('.game-name a')
    expect(link.attributes('href')).toBe('/game/180')
    expect(link.text()).toBe('~Hack~ Destiny of an Emperor 2.0')
    expect(link.attributes('data-stop')).toBeDefined()
    await link.trigger('click')
    expect(h.push).not.toHaveBeenCalled()
    await wrapper.get('.row-title').trigger('click')
    expect(h.push).toHaveBeenCalledWith('/game/180')
  })

  it('flips the favourite heart only after RomM accepts the write', async () => {
    const wrapper = mountRow()
    const heart = wrapper.get('.row-fav')
    expect(heart.attributes('aria-pressed')).toBe('false')
    await heart.trigger('click')
    await nextTick()
    expect(h.setFavorite).toHaveBeenCalledWith(expect.objectContaining({ id: 180 }), true)
    expect(wrapper.get('.row-fav').attributes('aria-pressed')).toBe('true')
    expect(wrapper.get('.row-fav').classes()).toContain('on')
  })

  it('keeps the heart off when the write fails', async () => {
    h.setFavorite.mockResolvedValue(false)
    const wrapper = mountRow()
    await wrapper.get('.row-fav').trigger('click')
    await nextTick()
    expect(wrapper.get('.row-fav').attributes('aria-pressed')).toBe('false')
  })

  it('opens the shared action menu from the ellipsis and the row from a click', async () => {
    const wrapper = mountRow()
    await wrapper.get('.row-more').trigger('click')
    expect(h.menuButton).toHaveBeenCalled()
    await wrapper.get('.row-title').trigger('click')
    expect(h.push).toHaveBeenCalledWith('/game/180')
  })
})
