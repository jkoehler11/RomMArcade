import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { RomMArcadePreset } from '@/theme'

/**
 * PrimeVue's surface scale is light → dark: surface.0 is the lightest step and
 * surface.950 the darkest, even in a dark scheme. Its dark tokens then use
 * surface.0 for text and surface.900 for overlay panels. Reversing the scale
 * (as a hand-built arcade palette is tempted to) makes every dialog and select
 * render on a grey light-theme surface. Guard the direction here.
 */
const dark = (RomMArcadePreset as unknown as {
  semantic: {
    colorScheme: {
      dark: {
        surface: Record<string, string>
        text: Record<string, string>
        overlay: Record<string, { background: string; color: string }>
      }
    }
  }
}).semantic.colorScheme.dark

/** The preset names the page's own tokens; this is what they are without a theme. */
const css = readFileSync('src/assets/arcade.css', 'utf8')
const token = (value: string): string => {
  const name = value.match(/^var\((--[\w-]+)\)$/)?.[1]
  return name ? css.match(new RegExp(`${name}: (#[0-9a-f]{6});`))?.[1] ?? value : value
}

function channels(hex: string): [number, number, number] {
  const value = token(hex).replace('#', '')
  return [0, 2, 4].map((offset) => Number.parseInt(value.slice(offset, offset + 2), 16)) as [number, number, number]
}

function luminance(hex: string): number {
  const [r, g, b] = channels(hex)
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

describe('PrimeVue theme', () => {
  it('keeps the surface scale light-to-dark', () => {
    expect(luminance(dark.surface['0'])).toBeGreaterThan(luminance(dark.surface['950']))
    expect(luminance(dark.surface['0'])).toBeGreaterThan(200)
    expect(luminance(dark.surface['950'])).toBeLessThan(30)
  })

  it('gives overlays the panel colour and light text, not a grey surface', () => {
    for (const overlay of [dark.overlay.select, dark.overlay.popover, dark.overlay.modal]) {
      expect(token(overlay.background)).toBe('#0f1829')
      expect(token(overlay.color)).toBe('#f4f8fc')
    }
    expect(token(dark.text.color)).toBe('#f4f8fc')
    expect(token(dark.text.mutedColor)).toBe('#a9b4c4')
  })

  /**
   * A palette is only as good as its worst pair.  These are the pairs the app
   * actually renders, at the sizes it renders them (WCAG relative luminance):
   * the panel a label sits on, and the muted step that carries 11px labels.
   */
  it('keeps the text steps readable on the panel they sit on', () => {
    const relative = (hex: string): number => {
      const [r, g, b] = channels(hex).map((c) => {
        const s = c / 255
        return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
      })
      return 0.2126 * r + 0.7152 * g + 0.0722 * b
    }
    const contrast = (a: string, b: string): number => {
      const [hi, lo] = [relative(a), relative(b)].sort((x, y) => y - x)
      return (hi + 0.05) / (lo + 0.05)
    }
    expect(contrast('#f4f8fc', '#0f1829')).toBeGreaterThan(10)
    expect(contrast('#a9b4c4', '#0f1829')).toBeGreaterThan(7)
    // --muted-2 carries 11px labels on the raised step, so it clears 4.5:1 there.
    expect(contrast('#8b97aa', '#1b2842')).toBeGreaterThan(4.5)
    expect(contrast('#34f2e8', '#0f1829')).toBeGreaterThan(7)
  })
})
