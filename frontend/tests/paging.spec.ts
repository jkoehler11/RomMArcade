import { describe, expect, it } from 'vitest'
import type { RomList } from '@/api/types'
import { nextRomOffset } from '@/lib/paging'

function page(offset: number, items: number, total: number): RomList {
  return {
    items: Array.from({ length: items }, (_, index) => ({ id: offset + index }) as RomList['items'][number]),
    total,
    limit: 150,
    offset,
  }
}

describe('nextRomOffset', () => {
  it('asks for the games after the last one loaded', () => {
    // A Genesis library bigger than one page: the second click has to skip the
    // 150 already on screen, which is the part "Load more" got wrong.
    expect(nextRomOffset([page(0, 150, 320)])).toBe(150)
    expect(nextRomOffset([page(0, 150, 320), page(150, 150, 320)])).toBe(300)
  })

  it('stops once the last page is on screen', () => {
    expect(nextRomOffset([page(0, 150, 320), page(150, 150, 320), page(300, 20, 320)])).toBeUndefined()
    expect(nextRomOffset([page(0, 12, 12)])).toBeUndefined()
  })

  it('says nothing when there is no library yet', () => {
    expect(nextRomOffset([])).toBeUndefined()
    expect(nextRomOffset([page(0, 0, 0)])).toBeUndefined()
  })
})
