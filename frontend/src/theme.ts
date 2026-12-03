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
        surface: {
          0: '#070910',
          50: '#0a0d18',
          100: '#0e1222',
          200: '#131830',
          300: '#1a2040',
          400: '#242c4c',
          500: '#2f385e',
          600: '#3a4570',
          700: '#4a5684',
          800: '#5d6a9b',
          900: '#8d97bb',
          950: '#e9edff',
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
        content: { background: '#0e1222', borderColor: '#242c4c' },
        overlay: { background: '#0e1222', borderColor: '#242c4c' },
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
