/**
 * The main app's theme.
 *
 * The same folders dress Big Picture (`kiosk/theme.ts`): a theme's `colors` and
 * text font are all the app needs, and the rest of its tokens (`arcade.css`)
 * are worked out from those.  An `app` section in `theme.json` can set colours
 * for the app alone, and name a style sheet for it.  docs/themes.md has it all.
 */
import type { ThemeEntry } from '@/api/types'
import { fileUrl, isColor, resolveTheme } from '@/kiosk/theme'
import { kept } from '@/lib/kept'
import { STORAGE_KEYS } from '@/lib/storage'

const STATUS = ['good', 'warning', 'bad'] as const
type Status = (typeof STATUS)[number]
const STATUS_COLORS: Record<'dark' | 'light', Record<Status, string>> = {
  dark: { good: '#55f2a4', warning: '#f5b83d', bad: '#ff7a7a' },
  // The bright ones can't be read on a light page.
  light: { good: '#12734a', warning: '#8a5700', bad: '#b8292f' },
}

export interface AppTheme {
  id: string
  name: string
  author: string
  scheme: 'dark' | 'light'
  /** Design token to value; empty for the look the app comes with. */
  tokens: Record<string, string>
  font: string
  css: string
}

type Loose = Record<string, unknown>
const section = (value: unknown): Loose =>
  (value && typeof value === 'object' && !Array.isArray(value) ? value as Loose : {})
const plain = (value: unknown): string => (typeof value === 'string' ? value.trim() : '')

/** How light a hex or rgb() colour is, 0 to 1 (WCAG); null for one in other words. */
export function luminance(color: string): number | null {
  let parts: number[] | null = null
  const hex = color.match(/^#([0-9a-f]+)$/i)?.[1]
  if (hex) {
    const full = hex.length < 6 ? [...hex].map((digit) => digit + digit).join('') : hex
    parts = [0, 2, 4].map((at) => parseInt(full.slice(at, at + 2), 16))
  } else if (/^rgba?\(/i.test(color) && !color.includes('%')) {
    parts = (color.match(/[\d.]+/g) ?? []).slice(0, 3).map(Number)
  }
  if (!parts || parts.length < 3 || parts.some(Number.isNaN)) return null
  const [r, g, b] = parts.map((part) => {
    const share = part / 255
    return share <= 0.04045 ? share / 12.92 : ((share + 0.055) / 1.055) ** 2.4
  }) as [number, number, number]
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

const mix = (one: string, share: number, other: string): string => `color-mix(in srgb, ${one} ${share}%, ${other})`

export function resolveAppTheme(entry?: ThemeEntry | null): AppTheme {
  const base = resolveTheme(entry)
  if (!base.id || !entry) return { id: '', name: base.name, author: '', scheme: 'dark', tokens: {}, font: '', css: '' }
  const own = section(entry.manifest.app)
  const given = section(own.colors)
  const pick = (name: string, fallback: string): string => {
    const color = plain(given[name])
    return color && isColor(color) ? color : fallback
  }
  const bg = pick('background', base.colors.background)
  const panel = pick('panel', base.colors.panel)
  const text = pick('text', base.colors.text)
  const muted = pick('muted', base.colors.muted)
  const accent = pick('accent', base.colors.accent)
  const line = pick('line', base.colors.line)
  const scheme = own.scheme === 'light' || own.scheme === 'dark' ? own.scheme : (luminance(bg) ?? 0) > 0.35 ? 'light' : 'dark'
  const light = scheme === 'light'
  const status = (name: Status): string => pick(name, STATUS_COLORS[scheme][name])
  return {
    id: base.id,
    name: base.name,
    author: base.author,
    scheme,
    tokens: {
      '--bg': bg,
      '--bg-soft': light ? mix(bg, 45, 'white') : mix(bg, 82, 'black'),
      '--panel': panel,
      '--panel-2': mix(panel, 94, text),
      '--panel-3': mix(panel, 87, text),
      '--line': line,
      '--line-soft': mix(line, 60, 'transparent'),
      '--line-strong': mix(text, light ? 30 : 20, 'transparent'),
      '--text': text,
      '--muted': muted,
      '--muted-2': mix(muted, 88, bg),
      '--cyan': accent,
      '--cyan-soft': mix(accent, 65, bg),
      // Where black and white text are equally easy to read.
      '--on-accent': (luminance(accent) ?? (light ? 0 : 1)) > 0.179 ? '#0a0a0a' : '#ffffff',
      '--on-status': light ? '#ffffff' : '#0a0a0a',
      '--magenta': pick('accent2', base.colors.accent2),
      '--green': status('good'),
      '--amber': status('warning'),
      '--red': status('bad'),
      '--shadow': light ? '0 18px 60px rgba(0, 0, 0, .22)' : '0 18px 60px rgba(0, 0, 0, .55)',
    },
    font: fileUrl(base, base.fonts.text),
    css: fileUrl(base, plain(own.css)),
  }
}

const STYLE_ID = 'app-theme'
const LINK_ID = 'app-theme-css'
/** What the page needs to look right before the settings have been read. */
interface Worn { id: string; style: string; css: string; light: boolean }

export function appThemeStyle(theme: AppTheme): string {
  const lines = Object.entries(theme.tokens).map(([token, value]) => `${token}: ${value};`)
  if (theme.font) lines.push('--font: "App Theme Text", "Inter", system-ui, sans-serif;')
  const face = theme.font ? `@font-face { font-family: "App Theme Text"; src: url("${theme.font}"); font-display: swap; }\n` : ''
  return `${face}:root { ${lines.join(' ')} }\nhtml { color-scheme: ${theme.scheme}; }`
}

function put(worn: Worn | null): void {
  document.getElementById(STYLE_ID)?.remove()
  document.getElementById(LINK_ID)?.remove()
  // Android's clock and gesture bar are drawn over the page (`MainActivity.kt`).
  ;(window as { rommarcadeBars?: { light(on: boolean): void } }).rommarcadeBars?.light(Boolean(worn?.light))
  if (!worn) {
    delete document.documentElement.dataset.appTheme
    return
  }
  document.documentElement.dataset.appTheme = worn.id
  const style = document.createElement('style')
  style.id = STYLE_ID
  style.textContent = worn.style
  document.head.append(style)
  if (!worn.css) return
  const link = document.createElement('link')
  link.id = LINK_ID
  link.rel = 'stylesheet'
  link.href = worn.css
  document.head.append(link)
}

/** Put a theme on the app, and keep it for the next start. */
export function applyAppTheme(theme: AppTheme): void {
  const worn = theme.id ? { id: theme.id, style: appThemeStyle(theme), css: theme.css, light: theme.scheme === 'light' } : null
  put(worn)
  try {
    if (worn) kept.setItem(STORAGE_KEYS.appTheme, JSON.stringify(worn))
    else kept.removeItem(STORAGE_KEYS.appTheme)
  } catch {
    /* the next start shows the built-in look until the settings are read */
  }
}

/** The look the app had when it closed, before anything is drawn. */
export function restoreAppTheme(): void {
  try {
    const worn = JSON.parse(kept.getItem(STORAGE_KEYS.appTheme) || 'null') as Worn | null
    put(worn?.id && worn.style ? worn : null)
  } catch {
    /* the settings say which theme it is in a moment */
  }
}
