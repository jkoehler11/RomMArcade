import { definePreset } from '@primeuix/themes'
import Aura from '@primeuix/themes/aura'

/**
 * PrimeVue carries the controls that need real behaviour — dialogs, selects,
 * tabs, checkboxes, progress.  Its tokens are pointed at the same arcade
 * palette the hand-written components use so a dropdown and a .btn sit on the
 * same shelf.
 */
export const RomMArcadePreset = definePreset(Aura, {
  semantic: {
    primary: {
      50: '#e9feff',
      100: '#c8fbff',
      200: '#9af6ff',
      300: '#5aecff',
      400: '#39e6ff',
      500: '#18c9e6',
      600: '#0fa4bf',
      700: '#0d8299',
      800: '#11677a',
      900: '#145563',
      950: '#06333d',
    },
    colorScheme: {
      dark: {
        // PrimeVue's surface scale runs light → dark (0 is the lightest step),
        // and its dark scheme swaps the roles: text is surface.0, overlays are
        // surface.900. Keeping the arcade palette on that axis is what stops
        // dialogs and selects from inheriting a grey light-theme surface.
        surface: {
          0: '#e9edff',
          50: '#8d97bb',
          100: '#5d6a9b',
          200: '#4a5684',
          300: '#3a4570',
          400: '#2f385e',
          500: '#242c4c',
          600: '#1a2040',
          700: '#131830',
          800: '#0e1222',
          900: '#0a0d18',
          950: '#070910',
        },
        primary: {
          color: '{primary.400}',
          contrastColor: '#04121a',
          hoverColor: '{primary.300}',
          activeColor: '{primary.200}',
        },
        highlight: {
          background: 'rgba(57, 230, 255, 0.16)',
          focusBackground: 'rgba(57, 230, 255, 0.24)',
          color: '#e9edff',
          focusColor: '#ffffff',
        },
        text: {
          color: '#e9edff',
          hoverColor: '#ffffff',
          mutedColor: '#8d97bb',
          hoverMutedColor: '#aab3d4',
        },
        content: { background: '#0e1222', borderColor: '#242c4c' },
        overlay: {
          select: { background: '#0e1222', borderColor: '#242c4c', color: '#e9edff' },
          popover: { background: '#0e1222', borderColor: '#242c4c', color: '#e9edff' },
          modal: { background: '#0e1222', borderColor: '#242c4c', color: '#e9edff' },
        },
        formField: {
          background: '#0a0d18',
          borderColor: '#242c4c',
          hoverBorderColor: '#3a4570',
          focusBorderColor: '#39e6ff',
          color: '#e9edff',
          placeholderColor: '#7a84a7',
          floatLabelColor: '#8d97bb',
          floatLabelFocusColor: '#39e6ff',
        },
      },
    },
  },
  components: {
    button: {
      root: { borderRadius: '10px' },
    },
    dialog: {
      root: { borderRadius: '18px' },
    },
  },
})
