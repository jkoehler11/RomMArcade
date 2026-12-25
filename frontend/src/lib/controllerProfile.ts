/**
 * Controller hardware profiles on the page side.
 *
 * The service detects the controller and answers the label set for the active
 * profile; this module carries the same defaults for a browser without that
 * answer and the pure helpers the tests use.  Prompt labels are what a person
 * reads on their own controller: Xbox A/B, PlayStation Cross/Circle, Switch's
 * labelled A/B, or an arcade stick's Stick / Button 1 / Button 2 / Start.
 */
import { isTv } from '@/lib/tauri'

export type ControllerProfile = 'keyboard' | 'xbox' | 'playstation' | 'nintendo' | 'arcade' | 'generic'

export interface PromptLabels {
  move: string
  accept: string
  back: string
  prev?: string
  next?: string
  start: string
}

export const CONTROLLER_LABELS: Record<ControllerProfile, PromptLabels> = {
  keyboard: { move: 'Arrows', accept: 'Enter', back: 'Esc', prev: '[', next: ']', start: '1' },
  xbox: { move: 'D-pad', accept: 'A', back: 'B', prev: 'LB', next: 'RB', start: 'Start' },
  playstation: { move: 'D-pad', accept: 'Cross', back: 'Circle', prev: 'L1', next: 'R1', start: 'Start' },
  nintendo: { move: 'D-pad', accept: 'A', back: 'B', prev: 'L', next: 'R', start: 'Start' },
  arcade: { move: 'Stick', accept: 'Button 1', back: 'Button 2', prev: 'L button', next: 'R button', start: 'Start' },
  generic: { move: 'D-pad', accept: 'A', back: 'B', prev: 'LB', next: 'RB', start: 'Start' },
}

/** A TV with no controller has its remote, whose keys arrive as a keyboard's. */
const REMOTE_LABELS: PromptLabels = { move: 'Arrows', accept: 'OK', back: 'Back', start: '' }

export const CONTROLLER_PROFILE_NAMES: Record<ControllerProfile, string> = {
  keyboard: 'Keyboard',
  xbox: 'Xbox controller',
  playstation: 'PlayStation controller',
  nintendo: 'Nintendo Switch controller',
  arcade: 'Arcade joystick',
  generic: 'Controller',
}

const PROFILE_IDS = new Set<string>(Object.keys(CONTROLLER_LABELS))

export function labelsForProfile(profile: string | undefined | null): PromptLabels {
  const key = String(profile || '').toLowerCase()
  if (key === 'keyboard' && isTv()) return { ...REMOTE_LABELS }
  if (PROFILE_IDS.has(key)) return { ...CONTROLLER_LABELS[key as ControllerProfile] }
  return { ...CONTROLLER_LABELS.generic }
}

export function profileName(profile: string | undefined | null): string {
  const key = String(profile || '').toLowerCase()
  if (key === 'keyboard' && isTv()) return 'Remote'
  if (PROFILE_IDS.has(key)) return CONTROLLER_PROFILE_NAMES[key as ControllerProfile]
  return CONTROLLER_PROFILE_NAMES.generic
}

export interface PromptHint {
  input: string
  action: string
  /** The whole legend entry, kept as one accessible string. */
  label: string
}

/**
 * Footer prompts, each input next to the action it performs.  Big Picture asks
 * for what works where it is: on the platforms a direction changes the platform
 * and there is nothing to go back to.
 */
export function shelfHints(profile: string | undefined | null, where: 'platforms' | 'games' | 'missing' = 'games'): PromptHint[] {
  const labels = labelsForProfile(profile)
  const keyboard = String(profile || '').toLowerCase() === 'keyboard'
  const to = keyboard ? 'to ' : ''
  const menu: PromptHint = { input: `Hold ${labels.accept}`, action: 'menu', label: `Hold ${labels.accept} ${keyboard ? 'for ' : ''}menu` }
  const verb = where === 'missing' ? 'install' : 'play'
  if (where === 'platforms') {
    const here: PromptHint[] = [
      { input: labels.move, action: 'move', label: `${labels.move} to change platform` },
      { input: labels.accept, action: 'open', label: `${labels.accept} ${to}open` },
      menu,
    ]
    if (!keyboard) here.push({ input: `Hold ${labels.back}`, action: 'exit', label: `Hold ${labels.back} exit` })
    return here
  }
  const hints: PromptHint[] = [
    { input: labels.move, action: 'move', label: `${labels.move} to move` },
    { input: labels.accept, action: verb, label: `${labels.accept} ${to}${verb}` },
    menu,
    { input: labels.back, action: 'back', label: `${labels.back} ${keyboard ? 'to go back' : 'back'}` },
  ]
  if (keyboard) return hints
  hints.push({ input: `Hold ${labels.back}`, action: 'exit', label: `Hold ${labels.back} exit` })
  return hints
}

export function shelfHintText(profile: string | undefined | null): string {
  return shelfHints(profile).map((hint) => hint.label).join(' · ')
}

/** The rows Settings shows: what each action is called on this hardware. */
export function mappingRows(profile: string | undefined | null): Array<{ action: string; input: string }> {
  const labels = labelsForProfile(profile)
  const rows = [
    { action: 'Move', input: labels.move },
    { action: 'Play or select', input: labels.accept },
    { action: 'Menu of a game or platform', input: `Hold ${labels.accept}` },
    { action: 'Back', input: labels.back },
    { action: 'Previous tab', input: labels.prev || '' },
    { action: 'Next tab', input: labels.next || '' },
    { action: 'Exit game or leave', input: labels.start },
  ]
  return rows.filter((row) => row.input)
}
