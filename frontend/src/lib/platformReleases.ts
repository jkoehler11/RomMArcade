import type { Platform } from '@/api/types'

/**
 * When each platform was first sold, for Big Picture's order.
 *
 * RomM has no release date for a platform, so they are kept here: the first
 * release anywhere, as exact as it matters for the order (year, month or day).
 * The Famicom and the Super Famicom are platforms of their own in RomM, so NES
 * and SNES carry the dates of the consoles sold under those names.  Keys are
 * RomM slugs and EmuLibrary ids.
 */
export const PLATFORM_RELEASES: Record<string, string> = {
  // Magnavox, Fairchild and the first cartridge consoles
  odyssey: '1972-09',
  'fairchild-channel-f': '1976-11',
  'rca-studio-ii': '1977-01',
  atari2600: '1977-09',
  astrocade: '1978-04',
  apf: '1978',
  'odyssey-2': '1978-12',
  intellivision: '1979-12',
  'epoch-cassette-vision': '1981-07',
  creativision: '1981',
  'arcadia-2001': '1982',
  'adventure-vision': '1982',
  colecovision: '1982-08',
  atari5200: '1982-11',
  vectrex: '1982-11',
  'videopac-g7400': '1983',
  'casio-pv-1000': '1983-10',
  'epoch-super-cassette-vision': '1984-07',
  atari7800: '1986-05',
  'amstrad-gx4000': '1990-09',
  'super-acan': '1995-10',
  'casio-loopy': '1995-10',
  // Nintendo
  'g-and-w': '1980-04',
  famicom: '1983-07-15',
  nes: '1985-10-18',
  fds: '1986-02',
  gb: '1989-04',
  sfam: '1990-11',
  snes: '1991-08',
  sgb: '1994-06',
  satellaview: '1995-04',
  virtualboy: '1995-07',
  n64: '1996-06',
  'sufami-turbo': '1996-08',
  'sufi-turbo': '1996-08',
  gbc: '1998-10',
  '64dd': '1999-12',
  gba: '2001-03',
  gc: '2001-09',
  'pokemon-mini': '2001-11',
  'e-reader': '2001-12',
  nds: '2004-11',
  wii: '2006-11-19',
  'nintendo-dsi': '2008-11',
  '3ds': '2011-02',
  wiiu: '2012-11',
  'new-nintendo-3ds': '2014-10',
  switch: '2017-03',
  'switch-2': '2025-06',
  // Sega
  sg1000: '1983-07-15',
  sms: '1985-10-20',
  genesis: '1988-10',
  gamegear: '1990-10',
  segacd: '1991-12',
  'sega-pico': '1993-06',
  saturn: '1994-11-22',
  sega32: '1994-11-21',
  segacd32: '1994-12',
  stv: '1995',
  vmu: '1998-07',
  dreamcast: '1998-11',
  // Sony
  psx: '1994-12-03',
  pocketstation: '1999-01',
  ps2: '2000-03',
  psp: '2004-12',
  ps3: '2006-11-11',
  psvita: '2011-12',
  ps4: '2013-11-15',
  ps5: '2020-11-12',
  // Microsoft
  xbox: '2001-11',
  xbox360: '2005-11',
  xboxone: '2013-11-22',
  'series-x-s': '2020-11-10',
  // NEC, SNK and the rest
  tg16: '1987-10',
  'turbografx-cd': '1988-12',
  supergrafx: '1989-12',
  'pc-fx': '1994-12-23',
  neogeoaes: '1990-04',
  neogeomvs: '1990-04',
  'neo-geo-cd': '1994-09',
  'neo-geo-pocket': '1998-10',
  'neo-geo-pocket-color': '1999-03',
  lynx: '1989-09',
  jaguar: '1993-11',
  'atari-jaguar-cd': '1995-09',
  'philips-cd-i': '1991-12',
  '3do': '1993-10',
  playdia: '1994-09',
  'apple-pippin': '1996-03',
  nuon: '2000',
  gamate: '1990',
  hartung: '1990',
  supervision: '1992',
  'mega-duck-slash-cougar-boy': '1993',
  'game-dot-com': '1997-09',
  wonderswan: '1999-03',
  'wonderswan-color': '2000-12',
  gp32: '2001-11',
  leapster: '2003',
  ngage: '2003-10',
  vsmile: '2004',
  gizmondo: '2005-03',
  hyperscan: '2006-10',
  uzebox: '2008',
  zeebo: '2009',
  arduboy: '2015',
  // Arcade
  arcade: '1971',
  daphne: '1983',
  cps1: '1988',
  model2: '1993',
  cps2: '1993',
  model3: '1996',
  cps3: '1996',
  naomi: '1998',
  hikaru: '1999',
  naomi2: '2000',
  naomigd: '2000',
  triforce: '2002',
  chihiro: '2002',
  atomiswave: '2003',
  'type-x': '2004',
  lindbergh: '2005',
  'visual-pinball': '2000',
  // Computers
  appleii: '1977-06',
  'trs-80': '1977-08',
  cpet: '1977-10',
  'ti-99': '1979-10',
  atari800: '1979-11',
  p2000t: '1980',
  'trs-80-color-computer': '1980-09',
  'vic-20': '1980-10',
  zx81: '1981-03',
  dos: '1981-08',
  'pc-8800-series': '1981',
  'pc-6001': '1981',
  bbcmicro: '1981-12',
  zxs: '1982-04',
  'dragon-32-slash-64': '1982-08',
  c64: '1982-08',
  'pc-9800-series': '1982-10',
  'fm-7': '1982-11',
  x1: '1982-11',
  'thomson-to': '1982',
  oric: '1983',
  spectravideo: '1983',
  multivision: '1983',
  'casio-pv-2000': '1983',
  'acorn-electron': '1983-08',
  msx: '1983-10',
  colecoadam: '1983-10',
  mac: '1984-01',
  acpc: '1984-06',
  'c-plus-4': '1984',
  c16: '1984',
  'thomson-mo5': '1984',
  c128: '1985',
  bk: '1985',
  enterprise: '1985',
  msx2: '1985',
  'atari-st': '1985-06',
  amiga: '1985-07',
  win: '1985-11',
  'apple-iigs': '1986-09',
  'sharp-x68000': '1987-03',
  'acorn-archimedes': '1987-06',
  'atari-xegs': '1987',
  'fm-towns': '1989-02',
  'sam-coupe': '1989',
  win3x: '1990-05',
  'msx-turbo': '1990',
  'commodore-cdtv': '1991-03',
  linux: '1991-09',
  'amiga-cd32': '1993-09',
  win9x: '1995-08',
  'palm-os': '1996',
  // Engines and platforms made of software
  'z-machine': '1979',
  doom: '1993-12',
  quake: '1996-06',
  browser: '1996',
  'rpg-maker': '2000',
  scummvm: '2001-10',
  ios: '2007',
  android: '2008',
  'pico-8': '2015',
  'tic-80': '2017',
  'wasm-4': '2021',
}

/** The names a platform goes by: RomM's slug, its folder, EmuLibrary's id. */
export function platformKeys(platform: Platform): string[] {
  const names = [platform.slug, platform.fs_slug, platform.local?.platform]
    .map((name) => String(name || '').trim().toLowerCase())
    .filter(Boolean)
  return [...new Set(names)]
}

/** `1991-08`, or empty for a platform nobody dated. */
export function releasedOn(platform: Platform): string {
  for (const key of platformKeys(platform)) {
    if (Object.hasOwn(PLATFORM_RELEASES, key)) return PLATFORM_RELEASES[key] ?? ''
  }
  return ''
}

export function platformName(platform: Platform): string {
  return platform.display_name || platform.name || platform.fs_slug || platform.slug
}

/** Oldest first; platforms without a date come last, by name. */
export function byRelease(left: Platform, right: Platform): number {
  const [a, b] = [releasedOn(left), releasedOn(right)]
  if (a !== b) {
    if (!a || !b) return a ? -1 : 1
    return a < b ? -1 : 1
  }
  return platformName(left).localeCompare(platformName(right))
}
