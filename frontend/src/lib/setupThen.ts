export type SetupThen = 'bigpicture' | 'kiosk' | ''

/**
 * What the command line asked for (`rommarcade bigpicture` or `kiosk`) on a
 * machine that has to be set up first (#268).  The shell puts it in the page's
 * address, so it survives a reload; the setup then has the whole screen and
 * hands over to what was asked for.
 */
export function setupThen(search = typeof location === 'undefined' ? '' : location.search): SetupThen {
  const then = new URLSearchParams(search).get('then')
  return then === 'bigpicture' || then === 'kiosk' ? then : ''
}
