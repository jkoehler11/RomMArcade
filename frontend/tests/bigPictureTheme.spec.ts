/** A Big Picture theme changes what it names, and a mistake in one costs only that setting. */
import { afterEach, describe, expect, it } from 'vitest'
import type { ThemeEntry } from '@/api/types'
import { buildShelf } from '@/kiosk/shelf'
import { applyTheme, imageUrl, resolveTheme, themeStyle } from '@/kiosk/theme'

const entry = (manifest: Record<string, unknown>, files: string[] = [], error = ''): ThemeEntry => ({ id: 'night', manifest, files, error })
const PLATFORMS = [
  { id: 1, name: 'SNES', slug: 'snes', fs_slug: 'snes', family_name: 'Nintendo', local: { installed_count: 1 } },
  { id: 2, name: 'Super Famicom', slug: 'sfam', fs_slug: 'sfc', local: { installed_count: 1, platform: 'snes' } },
  { id: 3, name: 'Atari 2600', slug: 'atari2600', local: { installed_count: 1 } },
]

afterEach(() => { document.head.innerHTML = '' })

describe('a theme', () => {
  it('lies over the built-in one', () => {
    const theme = resolveTheme(entry({ name: 'Night', colors: { accent: '#ff0000' }, layout: { listSide: 'right' } }))
    expect(theme.name).toBe('Night')
    expect(theme.colors.accent).toBe('#ff0000')
    expect(theme.colors.background).toBe(resolveTheme().colors.background)
    expect(theme.layout).toEqual({ listSide: 'right', neighbors: true, timeline: true, covers: true })
  })

  it('leaves out what it got wrong', () => {
    const theme = resolveTheme(entry({
      colors: { accent: 'red; } body { display: none', text: 7 },
      images: [],
      layout: { listSide: 'up', covers: 'no' },
      platforms: { snes: { released: 'soon', color: 'url(http://x)' }, nes: null },
    }))
    const plain = resolveTheme()
    expect(theme.colors).toEqual(plain.colors)
    expect(theme.images).toEqual(plain.images)
    expect(theme.layout).toEqual(plain.layout)
    expect(theme.platforms.snes).toEqual({ name: undefined, released: undefined, color: undefined })
    expect(resolveTheme(entry({ name: 'X' }, [], 'broken')).id).toBe('')
  })

  it('finds a picture by any name the platform has, then the default', () => {
    const theme = resolveTheme(entry({ images: { platform: 'art/{platform}.png', logo: 'gone.png' } }, ['art/gc.png', 'art/default.png', 'art/a b.png']))
    expect(imageUrl(theme, 'platform', ['ngc', 'gc', 'default'])).toBe('/api/themes/night/art/gc.png')
    expect(imageUrl(theme, 'platform', ['wii', 'default'])).toBe('/api/themes/night/art/default.png')
    expect(imageUrl(theme, 'platform', ['a b'])).toBe('/api/themes/night/art/a%20b.png')
    expect(imageUrl(theme, 'logo')).toBe('')
  })

  it('goes on the page and comes off again', () => {
    const theme = resolveTheme(entry({ colors: { accent: '#ff0000' }, fonts: { title: 'a.woff2' }, css: 'theme.css' }, ['a.woff2', 'theme.css']))
    expect(themeStyle(theme)).toContain('--cyan: #ff0000;')
    expect(themeStyle(theme)).toContain('src: url("/api/themes/night/a.woff2")')
    applyTheme(theme)
    applyTheme(theme)
    expect(document.head.querySelectorAll('style')).toHaveLength(1)
    expect(document.head.querySelector('link')?.getAttribute('href')).toBe('/api/themes/night/theme.css')
    expect(document.documentElement.dataset.theme).toBe('night')
    applyTheme(resolveTheme())
    expect(document.head.children).toHaveLength(0)
    expect(document.documentElement.dataset.theme).toBe('rommarcade')
  })
})

describe('the shelf', () => {
  const installs = [
    { rom_id: 1, name: 'Zelda', platform: 'snes', platform_slug: 'snes' },
    { rom_id: 2, name: 'Mother', platform: 'snes', platform_slug: 'sfam' },
    { rom_id: 3, name: 'Pitfall', platform: 'atari2600' },
    { rom_id: 4, name: 'Actraiser', platform: 'snes', platform_slug: 'snes' },
  ]
  const history = [2, 9, 1, 2].map((rom_id) => ({ rom_id, played_at: '' }))

  it('is the platforms by date, then what was played, then everything', () => {
    const shelf = buildShelf(PLATFORMS, installs, history, resolveTheme())
    expect(shelf.map((one) => one.name)).toEqual(['Atari 2600', 'Super Famicom', 'SNES', 'Recently played', 'All games'])
    // Two platforms of RomM's in one game folder keep their own games.
    expect(shelf[1]?.games.map((game) => game.name)).toEqual(['Mother'])
    expect(shelf[2]?.games.map((game) => game.name)).toEqual(['Actraiser', 'Zelda'])
    expect(shelf[2]).toMatchObject({ maker: 'Nintendo', released: '1991-08', count: 2, key: 'snes' })
    expect(shelf[0]?.maker).toBe('')
    expect(shelf[3]?.games.map((game) => game.name)).toEqual(['Mother', 'Zelda'])
    expect(shelf[4]?.count).toBe(4)
  })

  it('takes a name, a date and a colour from the theme', () => {
    const theme = resolveTheme(entry({ platforms: { snes: { name: 'Super NES', released: '1970', color: '#123456' } } }))
    // The Super Famicom's own names have no entry, EmuLibrary's id does.
    expect(buildShelf(PLATFORMS, installs, [], theme)[0]).toMatchObject({ name: 'Super NES', released: '1970', color: '#123456' })
  })

  it('is empty with no platforms, whatever was played', () => {
    expect(buildShelf([], installs, history, resolveTheme())).toEqual([])
  })
})
