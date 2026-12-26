/**
 * What each button of a pad does in a platform's games.
 *
 * By place on the pad and not by letter: `south` is an Xbox pad's A and a
 * Switch pad's B.  The sources are RetroArch's core library
 * (docs.libretro.com/library, and Mesen's own source for the NES, where that
 * page is out of date), and the bindings this app writes for the emulators of
 * their own (`src-tauri/src/domain/pad_bindings.rs`, `inputs.rs`).  Arcade
 * boards and platforms whose cores disagree are left out: no picture is better
 * than a wrong one.
 */
export type PadPlace =
  | 'south' | 'east' | 'west' | 'north'
  | 'l1' | 'r1' | 'l2' | 'r2'
  | 'select' | 'start' | 'dpad' | 'left' | 'right'

export type PadLayout = Partial<Record<PadPlace, string>>

const MOVE: PadLayout = { dpad: 'D-pad' }
const NES: PadLayout = { ...MOVE, east: 'A', south: 'B', select: 'Select', start: 'Start' }
const GBA: PadLayout = { ...NES, l1: 'L', r1: 'R' }
const SNES: PadLayout = { ...GBA, north: 'X', west: 'Y' }
const N3DS: PadLayout = { ...SNES, l1: 'ZL', r1: 'ZR', l2: 'L', r2: 'R', left: 'Circle Pad' }
const WIIU: PadLayout = { ...SNES, l2: 'ZL', r2: 'ZR', select: 'Minus', start: 'Plus', left: 'Left stick', right: 'Right stick' }
const N64: PadLayout = { ...MOVE, south: 'A', west: 'B', l1: 'L', r1: 'R', l2: 'Z', start: 'Start', left: 'Control Stick', right: 'C buttons' }
const GAMECUBE: PadLayout = {
  ...MOVE, south: 'A', east: 'B', west: 'X', north: 'Y', r1: 'Z', l2: 'L', r2: 'R', start: 'Start', left: 'Control Stick', right: 'C-stick',
}
const WII: PadLayout = {
  ...MOVE, south: 'A', east: 'B', r2: 'B', west: '1', north: '2', select: 'Minus', start: 'Plus',
  l1: 'Nunchuk C', l2: 'Nunchuk Z', r1: 'Shake', left: 'Nunchuk stick', right: 'Point',
}
const PSP: PadLayout = {
  ...MOVE, south: 'Cross', east: 'Circle', west: 'Square', north: 'Triangle', l1: 'L', r1: 'R', select: 'Select', start: 'Start', left: 'Analog stick',
}
const PLAYSTATION: PadLayout = { ...PSP, l1: 'L1', r1: 'R1', l2: 'L2', r2: 'R2', left: 'Left stick', right: 'Right stick' }
const GENESIS: PadLayout = { ...MOVE, west: 'A', south: 'B', east: 'C', l1: 'X', north: 'Y', r1: 'Z', select: 'Mode', start: 'Start' }
const MASTER: PadLayout = { ...MOVE, south: '1', east: '2', start: 'Start or Pause' }
const SATURN: PadLayout = {
  ...MOVE, south: 'A', east: 'B', r1: 'C', west: 'X', north: 'Y', l1: 'Z', l2: 'L', r2: 'R', start: 'Start',
}
const DREAMCAST: PadLayout = {
  ...MOVE, south: 'A', east: 'B', west: 'X', north: 'Y', l2: 'L trigger', r2: 'R trigger', start: 'Start', left: 'Analog stick',
}
const XBOX: PadLayout = {
  ...MOVE, south: 'A', east: 'B', west: 'X', north: 'Y', l2: 'Left trigger', r2: 'Right trigger',
  select: 'Back', start: 'Start', left: 'Left stick', right: 'Right stick',
}
const PC_ENGINE: PadLayout = { ...MOVE, east: 'I', south: 'II', select: 'Select', start: 'Run' }
const NEO_GEO_POCKET: PadLayout = { ...MOVE, south: 'A', east: 'B', start: 'Option' }

/** By EmuLibrary's id for the platform. */
export const PAD_LAYOUTS: Record<string, PadLayout> = {
  'nes': NES, 'famicom': NES, 'fds': NES, 'gb': NES, 'gbc': NES, 'gba': GBA,
  'snes': SNES, 'sfam': SNES, 'satellaview': SNES, 'nds': SNES, 'nintendo-dsi': SNES,
  '3ds': N3DS, 'new-nintendo-3ds': N3DS, 'wiiu': WIIU, 'switch': WIIU,
  'n64': N64, '64dd': N64, 'gc': GAMECUBE, 'wii': WII,
  'psx': PLAYSTATION, 'ps2': PLAYSTATION, 'ps3': PLAYSTATION, 'psp': PSP,
  'genesis': GENESIS, 'segacd': GENESIS, 'sega32': GENESIS, 'segacd32': GENESIS,
  'sms': MASTER, 'gamegear': MASTER, 'sg1000': MASTER, 'saturn': SATURN, 'dreamcast': DREAMCAST,
  'xbox': { ...XBOX, l1: 'White', r1: 'Black' }, 'xbox360': { ...XBOX, l1: 'LB', r1: 'RB' },
  'tg16': PC_ENGINE, 'turbografx-cd': PC_ENGINE, 'supergrafx': PC_ENGINE,
  'atari2600': { ...MOVE, south: 'Fire', select: 'Select', start: 'Reset' },
  'atari7800': { ...MOVE, south: 'Button 1', east: 'Button 2', select: 'Select', start: 'Pause' },
  'lynx': { ...MOVE, east: 'A', south: 'B', l1: 'Option 1', r1: 'Option 2', start: 'Pause' },
  'jaguar': { ...MOVE, east: 'A', south: 'B', west: 'C', select: 'Pause', start: 'Option' },
  'neo-geo-pocket': NEO_GEO_POCKET, 'neo-geo-pocket-color': NEO_GEO_POCKET,
  'virtualboy': { dpad: 'Left D-pad', right: 'Right D-pad', east: 'A', south: 'B', l1: 'L', r1: 'R', select: 'Select', start: 'Start' },
  '3do': { ...MOVE, west: 'A', south: 'B', east: 'C', l1: 'L', r1: 'R', select: 'Stop', start: 'Play' },
}

export function padLayout(keys: string[]): PadLayout | undefined {
  for (const key of keys) if (Object.hasOwn(PAD_LAYOUTS, key)) return PAD_LAYOUTS[key]
  return undefined
}

/**
 * What a TV remote does in RetroArch, which takes it for a keyboard: OK is Enter,
 * its Start, and Back is also its X key, the right face button.  The other
 * buttons sit on keys a remote doesn't have (RetroArch's android_key_state.h).
 */
export function remoteKeys(layout?: PadLayout): { keys: Array<{ name: string; does: string }>; missing: string } {
  const start = layout ? layout.start : 'Start'
  const back = layout ? layout.east : 'A on a RetroArch controller'
  const pressed = [layout?.dpad, start, back]
  const missing = layout ? [...new Set(Object.values(layout))].filter((one) => !pressed.includes(one)) : []
  return {
    keys: [
      { name: 'Arrows', does: 'D-pad' },
      { name: 'OK', does: start ?? 'Nothing' },
      { name: 'Back', does: back ?? 'Nothing' },
    ],
    missing: !layout ? 'Every other button needs a controller.' : missing.length ? `Needs a controller: ${missing.join(', ')}.` : '',
  }
}
