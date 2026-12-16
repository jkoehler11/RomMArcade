import ares from '@/assets/emulators/ares.svg'
import azahar from '@/assets/emulators/azahar.svg'
import cemu from '@/assets/emulators/cemu.png'
import desmume from '@/assets/emulators/desmume.svg'
import dolphin from '@/assets/emulators/dolphin.png'
import duckstation from '@/assets/emulators/duckstation.png'
import flycast from '@/assets/emulators/flycast.png'
import mame from '@/assets/emulators/mame.png'
import melonds from '@/assets/emulators/melonds.svg'
import mgba from '@/assets/emulators/mgba.png'
import pcsx2 from '@/assets/emulators/pcsx2.png'
import ppsspp from '@/assets/emulators/ppsspp.png'
import retroarch from '@/assets/emulators/retroarch.svg'
import rpcs3 from '@/assets/emulators/rpcs3.svg'
import shadps5 from '@/assets/emulators/shadps5.svg'
import snes9x from '@/assets/emulators/snes9x.svg'
import vita3k from '@/assets/emulators/vita3k.svg'
import xemu from '@/assets/emulators/xemu.svg'
import xenia from '@/assets/emulators/xenia.png'

/**
 * EmuLibrary's emulator ids mapped to bundled official icons. The set is
 * deliberately small: an emulator missing here keeps its plain name instead of
 * borrowing a generic glyph. Several launcher ids differ from the catalogue id,
 * and Lime3DS became Azahar, so those resolve through the alias table.
 */
const icons: Record<string, string> = {
  ares,
  azahar,
  cemu,
  desmume,
  dolphin,
  duckstation,
  flycast,
  mame,
  melonds,
  mgba,
  pcsx2,
  ppsspp,
  retroarch,
  rpcs3,
  shadps5,
  snes9x,
  vita3k,
  xemu,
  xenia,
}

const aliases: Record<string, string> = {
  shadps4: 'shadps5',
  lime3ds: 'azahar',
  'xenia-emu': 'xenia',
  'xenia-canary': 'xenia',
  'xemu-emu': 'xemu',
  'dolphin-emu': 'dolphin',
  'pcsx2-qt': 'pcsx2',
}

function key(value: string | null | undefined): string {
  return String(value || '').trim().toLowerCase()
}

/** The bundled icon id an emulator id or display name resolves to, or ''. */
export function emulatorIconId(value: string | null | undefined): string {
  const raw = key(value)
  if (!raw) return ''
  const target = aliases[raw] || raw
  if (icons[target]) return target
  const compact = raw.replace(/[\s_]+/g, '')
  const compactTarget = aliases[compact] || compact
  return icons[compactTarget] ? compactTarget : ''
}

/** Resolve an emulator id or display name to its bundled icon URL. */
export function emulatorIcon(value: string | null | undefined): string {
  const id = emulatorIconId(value)
  return (id && icons[id]) || ''
}
