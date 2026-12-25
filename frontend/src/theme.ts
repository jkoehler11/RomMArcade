import { definePreset } from '@primeuix/themes'
import Aura from '@primeuix/themes/aura'

/** Part text, part page: the greys between the two. */
const step = (text: number): string => `color-mix(in srgb, var(--text) ${text}%, var(--bg))`
const floating = { background: 'var(--panel)', borderColor: 'var(--line)', color: 'var(--text)' }

/**
 * PrimeVue carries the controls that need real behaviour — dialogs, selects,
 * tabs, checkboxes, progress.  Its tokens are pointed at the same navy-and-teal
 * palette the hand-written components use so a dropdown and a .btn sit on the
 * same shelf.  They name the page's own tokens (`arcade.css`), so a theme
 * (`lib/appTheme.ts`) that sets those has set these too.
 *
 * The palette follows RecompLauncher's scale: one accent per screen, art
 * carries the colour, and every surface is a step of the same blue-grey ramp.
 * The shape is borrowed; no colour token is copied from that project's code.
 */
export const RomMArcadePreset = definePreset(Aura, {
  semantic: {
    primary: {
      50: '#e6fffd',
      100: '#bffdf9',
      200: '#8bf9f2',
      300: '#5df6ee',
      400: '#34f2e8',
      500: '#1ad4ca',
      600: '#0fadb0',
      700: '#0d8692',
      800: '#116a78',
      900: '#145763',
      950: '#06333b',
    },
    colorScheme: {
      dark: {
        // PrimeVue's surface scale runs light → dark (0 is the lightest step),
        // and its dark scheme swaps the roles: text is surface.0, overlays are
        // surface.900. Keeping the palette on that axis is what stops dialogs
        // and selects from inheriting a grey light-theme surface.
        surface: {
          0: 'var(--text)',
          50: 'var(--muted)',
          100: 'var(--muted-2)',
          200: step(40),
          300: step(30),
          400: step(22),
          500: step(15),
          600: 'var(--panel-3)',
          700: 'var(--panel-2)',
          800: 'var(--panel)',
          900: 'var(--bg)',
          950: 'var(--bg-soft)',
        },
        primary: {
          color: 'var(--cyan)',
          contrastColor: 'var(--on-accent)',
          hoverColor: 'color-mix(in srgb, var(--cyan) 85%, var(--text))',
          activeColor: 'color-mix(in srgb, var(--cyan) 70%, var(--text))',
        },
        highlight: {
          background: 'color-mix(in srgb, var(--cyan) 16%, transparent)',
          focusBackground: 'color-mix(in srgb, var(--cyan) 24%, transparent)',
          color: 'var(--text)',
          focusColor: 'var(--text)',
        },
        text: {
          color: 'var(--text)',
          hoverColor: 'var(--text)',
          mutedColor: 'var(--muted)',
          hoverMutedColor: 'color-mix(in srgb, var(--text) 35%, var(--muted))',
        },
        content: { background: 'var(--panel)', borderColor: 'var(--line)' },
        overlay: { select: floating, popover: floating, modal: floating },
        formField: {
          background: 'var(--bg-soft)',
          borderColor: 'var(--line)',
          hoverBorderColor: 'var(--line-strong)',
          focusBorderColor: 'var(--cyan)',
          color: 'var(--text)',
          placeholderColor: 'var(--muted-2)',
          floatLabelColor: 'var(--muted)',
          floatLabelFocusColor: 'var(--cyan)',
        },
      },
    },
  },
  components: {
    button: {
      root: { borderRadius: '8px' },
    },
    dialog: {
      root: { borderRadius: '12px' },
    },
  },
})
