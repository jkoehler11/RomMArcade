/**
 * What a Big Picture theme is: a `theme.json` laid over the one RomMArcade
 * comes with (`themes/rommarcade.json`), so a theme only says what it changes.
 *
 * A person's own themes are folders in `themes/` in the data directory, listed
 * and served by the app (`src-tauri/src/domain/themes.rs`).  Everything read
 * from one is checked here: a mistake in a theme costs that one setting and
 * never the screen.  docs/themes.md is the reference for people who make them.
 */
import type { Platform, ThemeEntry } from '@/api/types'
import { platformKeys } from '@/lib/platformReleases'
import builtIn from './themes/rommarcade.json'

const COLORS = ['background', 'panel', 'text', 'muted', 'accent', 'accent2', 'line'] as const
type ColorName = (typeof COLORS)[number]

/** The design tokens (`arcade.css`) each theme colour sets. */
const TOKENS: Record<ColorName, string[]> = {
  background: ['--bg', '--bg-soft'],
  panel: ['--panel', '--panel-2', '--panel-3'],
  text: ['--text'],
  muted: ['--muted', '--muted-2'],
  accent: ['--cyan'],
  accent2: ['--magenta'],
  line: ['--line'],
}

const IMAGES = ['logo', 'background', 'platform', 'platformLogo', 'platformBackground'] as const
export type ImageName = (typeof IMAGES)[number]

export interface PlatformTheme {
  name?: string
  /** `1990` or `1990-11`: moves the platform in the order. */
  released?: string
  color?: string
}

export interface Theme {
  id: string
  name: string
  author: string
  colors: Record<ColorName, string>
  fonts: { title: string; text: string }
  images: Record<ImageName, string>
  layout: { listSide: 'left' | 'right'; neighbors: boolean; timeline: boolean; covers: boolean }
  /** Seconds on a game before its video plays, and whether it is cropped to fill. */
  video: { delay: number; fit: 'contain' | 'cover' }
  platforms: Record<string, PlatformTheme>
  css: string
  files: ReadonlySet<string>
}

type Loose = Record<string, unknown>

const section = (value: unknown): Loose =>
  (value && typeof value === 'object' && !Array.isArray(value) ? value as Loose : {})
const text = (value: unknown, fallback = ''): string => (typeof value === 'string' ? value.trim() : fallback)
const flag = (value: unknown, fallback: boolean): boolean => (typeof value === 'boolean' ? value : fallback)

/** One plain CSS colour: nothing that could end the declaration it lands in. */
export function isColor(value: string): boolean {
  return /^(#[0-9a-f]{3,8}|[a-z]+|(rgb|hsl|oklch|oklab|lch|lab)a?\([\d\s.,%/a-z-]+\))$/i.test(value)
}

export function resolveTheme(entry?: ThemeEntry | null): Theme {
  const own = section(entry && !entry.error ? entry.manifest : null)
  const colors = { ...builtIn.colors } as Record<ColorName, string>
  for (const name of COLORS) {
    const color = text(section(own.colors)[name])
    if (color && isColor(color)) colors[name] = color
  }
  const images = { ...builtIn.images } as Record<ImageName, string>
  for (const name of IMAGES) images[name] = text(section(own.images)[name], images[name])
  const layout = section(own.layout)
  const video = section(own.video)
  const platforms: Record<string, PlatformTheme> = {}
  for (const [slug, raw] of Object.entries(section(own.platforms))) {
    const from = section(raw)
    const released = text(from.released)
    const color = text(from.color)
    platforms[slug.toLowerCase()] = {
      name: text(from.name) || undefined,
      released: /^\d{4}(-\d\d){0,2}$/.test(released) ? released : undefined,
      color: isColor(color) ? color : undefined,
    }
  }
  return {
    id: entry && !entry.error ? entry.id : '',
    name: text(own.name) || (entry && !entry.error ? entry.id : builtIn.name),
    author: text(own.author),
    colors,
    fonts: { title: text(section(own.fonts).title), text: text(section(own.fonts).text) },
    images,
    layout: {
      listSide: layout.listSide === 'right' ? 'right' : 'left',
      neighbors: flag(layout.neighbors, builtIn.layout.neighbors),
      timeline: flag(layout.timeline, builtIn.layout.timeline),
      covers: flag(layout.covers, builtIn.layout.covers),
    },
    video: {
      delay: typeof video.delay === 'number' ? Math.min(30, Math.max(0.5, video.delay)) : builtIn.video.delay,
      fit: video.fit === 'cover' ? 'cover' : 'contain',
    },
    platforms,
    css: text(own.css),
    files: new Set(entry?.files ?? []),
  }
}

export function fileUrl(theme: Theme, path: string): string {
  if (!theme.id || !theme.files.has(path)) return ''
  return `/api/themes/${encodeURIComponent(theme.id)}/${path.split('/').map(encodeURIComponent).join('/')}`
}

/** The names a theme may use for what is on screen; `default` is the last. */
export function themeKeys(platform: Platform | undefined, id: string): string[] {
  return [...(platform ? platformKeys(platform) : [id]), 'default']
}

/**
 * A theme's picture, or empty when it has none.  `{platform}` in the path is
 * tried as each name the platform goes by; the app listed the theme's files, so
 * nothing is asked for that isn't there.
 */
export function imageUrl(theme: Theme, name: ImageName, keys: string[] = ['default']): string {
  const path = theme.images[name]
  if (!path) return ''
  if (!path.includes('{platform}')) return fileUrl(theme, path)
  for (const key of keys) {
    const url = fileUrl(theme, path.replaceAll('{platform}', key))
    if (url) return url
  }
  return ''
}

export function platformTheme(theme: Theme, keys: string[]): PlatformTheme {
  for (const key of keys) if (Object.hasOwn(theme.platforms, key)) return theme.platforms[key] ?? {}
  return {}
}

const STYLE_ID = 'big-picture-theme'
const LINK_ID = 'big-picture-theme-css'

/** The style sheet a theme's colours, fonts and backdrop come to. */
export function themeStyle(theme: Theme): string {
  const lines: string[] = []
  // The app's own tokens already are the built-in theme.
  if (theme.id) {
    for (const name of COLORS) for (const token of TOKENS[name]) lines.push(`${token}: ${theme.colors[name]};`)
  }
  const faces: string[] = []
  for (const [token, family, path] of [
    ['--bp-title-font', 'Big Picture Title', theme.fonts.title],
    ['--font', 'Big Picture Text', theme.fonts.text],
  ] as const) {
    const url = fileUrl(theme, path)
    if (!url) continue
    faces.push(`@font-face { font-family: "${family}"; src: url("${url}"); font-display: swap; }`)
    lines.push(`${token}: "${family}", "Inter", system-ui, sans-serif;`)
  }
  return `${faces.join('\n')}\n:root { ${lines.join(' ')} }`
}

/** Put a theme on the page; the built-in one takes the last one off. */
export function applyTheme(theme: Theme): void {
  document.getElementById(STYLE_ID)?.remove()
  document.getElementById(LINK_ID)?.remove()
  document.documentElement.dataset.theme = theme.id || 'rommarcade'
  if (!theme.id) return
  const style = document.createElement('style')
  style.id = STYLE_ID
  style.textContent = themeStyle(theme)
  document.head.append(style)
  const css = fileUrl(theme, theme.css)
  if (!css) return
  const link = document.createElement('link')
  link.id = LINK_ID
  link.rel = 'stylesheet'
  link.href = css
  document.head.append(link)
}
