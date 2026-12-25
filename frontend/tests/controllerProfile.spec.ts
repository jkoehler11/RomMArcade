/**
 * The hardware profile decides what the prompts call the buttons.  A pad kept
 * the same two labels for every controller before: Xbox's A/B, PlayStation's
 * Cross/Circle, a Switch pad's physical A/B and an arcade stick's Stick /
 * Button 1 / Button 2 all have different truth.
 */
import { describe, expect, it } from 'vitest'
import {
  labelsForProfile,
  mappingRows,
  shelfHintText,
  shelfHints,
} from '@/lib/controllerProfile'

describe('controller prompt labels', () => {
  it('names an Xbox pad A/B and an arcade stick Stick/Button 1/Start', () => {
    expect(labelsForProfile('xbox')).toMatchObject({ move: 'D-pad', accept: 'A', back: 'B', start: 'Start' })
    const arcade = labelsForProfile('arcade')
    expect(arcade).toMatchObject({ move: 'Stick', accept: 'Button 1', back: 'Button 2', start: 'Start' })
    expect(shelfHintText('arcade')).toBe('Stick to move · Button 1 play · Hold Button 1 menu · Button 2 back · Hold Button 2 exit')
  })

  it('names PlayStation shapes and Switch physical labels', () => {
    expect(labelsForProfile('playstation')).toMatchObject({ accept: 'Cross', back: 'Circle' })
    expect(labelsForProfile('nintendo')).toMatchObject({ accept: 'A', back: 'B' })
  })

  it('keeps the keyboard legend short and true', () => {
    expect(shelfHints('keyboard').map((hint) => hint.input)).toEqual(['Arrows', 'Enter', 'Hold Enter', 'Esc'])
    expect(shelfHintText('keyboard')).toBe('Arrows to move · Enter to play · Hold Enter for menu · Esc to go back')
  })

  it('names what works on the platforms, where there is nothing to go back to', () => {
    const text = (profile: string) => shelfHints(profile, 'platforms').map((hint) => hint.label).join(' · ')
    expect(text('xbox')).toBe('D-pad to change platform · A open · Hold A menu · Hold B exit')
    expect(text('keyboard')).toBe('Arrows to change platform · Enter to open · Hold Enter for menu')
  })

  it('builds mapping rows from the profile labels', () => {
    const rows = mappingRows('arcade')
    expect(rows).toContainEqual({ action: 'Play or select', input: 'Button 1' })
    expect(rows).toContainEqual({ action: 'Back', input: 'Button 2' })
    expect(rows).toContainEqual({ action: 'Exit game or leave', input: 'Start' })
    expect(rows.every((row) => row.input)).toBe(true)
  })

  it('falls back to generic labels for an unknown profile', () => {
    expect(labelsForProfile('whatever')).toMatchObject({ accept: 'A', back: 'B' })
  })
})
