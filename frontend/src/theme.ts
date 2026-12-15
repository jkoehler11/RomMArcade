import { definePreset } from '@primeuix/themes'
import Aura from '@primeuix/themes/aura'

/**
 * PrimeVue carries the controls that need real behaviour — dialogs, selects,
 * tabs, checkboxes, progress.  Its tokens are pointed at the same navy-and-teal
 * palette the hand-written components use so a dropdown and a .btn sit on the
 * same shelf.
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
          0: '#f4f8fc',
          50: '#a9b4c4',
          100: '#7d8ba1',
          200: '#647391',
          300: '#4d5c7c',
          400: '#3a4866',
          500: '#2b3752',
          600: '#1b2842',
          700: '#141f33',
          800: '#0f1829',
          900: '#0b1220',
          950: '#070d18',
        },
        primary: {
          color: '{primary.400}',
          contrastColor: '#04141a',
          hoverColor: '{primary.300}',
          activeColor: '{primary.200}',
        },
        highlight: {
          background: 'rgba(52, 242, 232, 0.16)',
          focusBackground: 'rgba(52, 242, 232, 0.24)',
          color: '#f4f8fc',
          focusColor: '#ffffff',
        },
        text: {
          color: '#f4f8fc',
          hoverColor: '#ffffff',
          mutedColor: '#a9b4c4',
          hoverMutedColor: '#c3ccda',
        },
        content: { background: '#0f1829', borderColor: 'rgba(244, 248, 252, 0.10)' },
        overlay: {
          select: { background: '#0f1829', borderColor: 'rgba(244, 248, 252, 0.10)', color: '#f4f8fc' },
          popover: { background: '#0f1829', borderColor: 'rgba(244, 248, 252, 0.10)', color: '#f4f8fc' },
          modal: { background: '#0f1829', borderColor: 'rgba(244, 248, 252, 0.10)', color: '#f4f8fc' },
        },
        formField: {
          background: '#08101c',
          borderColor: 'rgba(244, 248, 252, 0.10)',
          hoverBorderColor: 'rgba(244, 248, 252, 0.16)',
          focusBorderColor: '#34f2e8',
          color: '#f4f8fc',
          placeholderColor: '#8b97aa',
          floatLabelColor: '#a9b4c4',
          floatLabelFocusColor: '#34f2e8',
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
