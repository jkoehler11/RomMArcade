/**
 * URL-handler copy and diagnostics payload for About's URL scheme dialog (#467).
 *
 * Kept out of the component so the clipboard payload asserted in tests is the
 * same string a person pastes into a bug report, composed from the fields the
 * payload already carries.
 */
import type { DeeplinkStatus } from '@/api/types'

export const LINK_STILL_WORKS = 'Opening games from inside RomMArcade still works.'
export const LINK_HINT_DESKTOP_REGISTERED =
  'The desktop app registers the handler itself on launch; no action is needed.'
export const LINK_HINT_DESKTOP_RETRY =
  'Close the window and start RomMArcade again to retry registration.'
export const LINK_HINT_SERVICE_REGISTERED = 'Links from RomM open the app. No action is needed.'
export const LINK_HINT_SERVICE_MISSING =
  'Install the handler with packaging/rommarcade-url.desktop, then approve the button in RomM.'

export interface DeeplinkSource {
  version?: string
  build?: string
  runtime?: string
  deeplink?: DeeplinkStatus | null
}

/** What About's "Copy diagnostics" writes for a not-registered handler. */
export function diagnosticsPayload(info: DeeplinkSource): string {
  const version = info.version || 'unknown'
  const build = info.build ? ` (${info.build})` : ''
  const runtime = info.runtime || 'unknown'
  const cause = info.deeplink?.error ? ` (${info.deeplink.error})` : ''
  return `RomMArcade ${version}${build}\nruntime: ${runtime}\ndeeplink: not registered${cause}`
}
