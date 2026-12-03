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

function channels(hex: string): [number, number, number] {
  const value = hex.replace('#', '')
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
      expect(overlay.background).toBe('#0e1222')
      expect(overlay.color).toBe('#e9edff')
    }
    expect(dark.text.color).toBe('#e9edff')
    expect(dark.text.mutedColor).toBe('#8d97bb')
  })
})
