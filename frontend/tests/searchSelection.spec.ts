import { describe, expect, it } from 'vitest'
import type { SearchHit } from '@/lib/search'
import {
  activeHit,
  firstSelection,
  hitKey,
  lastSelection,
  moveSelection,
  rowId,
  selectionAfterUpdate,
} from '@/lib/searchSelection'

function hit(type: SearchHit['type'], id: string | number, title = `Hit ${id}`): SearchHit {
  return {
    type, id, title, subtitle: '', platform: '', platform_slug: '', thumb: null,
    route: `/game/${id}`, score: 100, matched_field: 'title', unavailable: null, fields: [],
  }
}

describe('search selection', () => {
  it('keys a row by type and id, and builds a stable DOM id', () => {
    expect(hitKey(hit('game', 7))).toBe('game:7')
    expect(rowId(hit('bios', 'snes/chrono.bin'))).toBe('search-row-bios-snes-chrono-bin')
  })

  it('keeps the same game selected when a newer body reorders the rows', () => {
    const before = [hit('game', 1), hit('game', 2), hit('game', 3)]
    const selected = selectionAfterUpdate(null, before)
    const after = [hit('game', 3), hit('game', 1), hit('game', 2)]
    expect(selectionAfterUpdate(selected, after)).toEqual({ key: 'game:1', index: 1 })
  })

  it('clamps to a neighbour when the highlighted hit disappears', () => {
    const before = [hit('game', 1), hit('game', 2), hit('game', 3)]
    const selected = moveSelection(firstSelection(before), before, 2) // index 2
    const after = before.slice(0, 2) // the third row vanished
    expect(selectionAfterUpdate(selected, after)).toEqual({ key: 'game:2', index: 1 })
  })

  it('resolves Enter against what is rendered now, not what was highlighted', () => {
    const before = [hit('game', 1), hit('game', 2)]
    const selected = moveSelection(firstSelection(before), before, 1)
    expect(activeHit(selected, before)?.id).toBe(2)
    // The row is gone from the body that just landed: Enter must do nothing,
    // never open whatever slid into index 1.
    expect(activeHit(selected, [hit('game', 9)])).toBeNull()
  })

  it('clamps movement at both ends and offers first/last for Home/End', () => {
    const rows = [hit('game', 1), hit('game', 2), hit('game', 3)]
    expect(moveSelection(null, rows, -1)).toEqual({ key: 'game:1', index: 0 })
    expect(moveSelection(lastSelection(rows), rows, 5)).toEqual({ key: 'game:3', index: 2 })
    expect(firstSelection(rows)).toEqual({ key: 'game:1', index: 0 })
    expect(lastSelection(rows)).toEqual({ key: 'game:3', index: 2 })
  })

  it('has no selection when there are no rows', () => {
    expect(firstSelection([])).toBeNull()
    expect(selectionAfterUpdate({ key: 'game:1', index: 0 }, [])).toBeNull()
    expect(moveSelection(null, [], 1)).toBeNull()
  })
})
