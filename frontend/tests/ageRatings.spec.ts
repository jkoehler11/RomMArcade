/**
 * An age rating is a plaque in its board's colour.  These rows pin the lookup
 * for the spellings RomM sends, and the ratings that stay a text chip.
 */
import { describe, expect, it } from 'vitest'
import { ratingPlaque } from '@/lib/ageRatings'

describe('ratingPlaque', () => {
  it('colours a rating the way its board does', () => {
    const pegi = (rating: string) => ratingPlaque({ category: 'PEGI', rating })!.fill
    expect(pegi('3')).toBe(pegi('7'))
    expect(pegi('12')).toBe(pegi('16'))
    expect(new Set([pegi('3'), pegi('12'), pegi('18')]).size).toBe(3)
    expect(ratingPlaque({ category: 'ESRB', rating: 'E10+' })).toMatchObject({ text: 'E10+', board: 'ESRB' })
  })

  it('reads a rating with a plus sign or a space as the same rating', () => {
    expect(ratingPlaque({ category: 'GRAC', rating: '12+' })!.fill).toBe(ratingPlaque({ category: 'GRAC', rating: '12' })!.fill)
    expect(ratingPlaque({ category: 'ACB', rating: 'MA 15+' })).toMatchObject({ text: 'MA15+' })
    expect(ratingPlaque({ category: 'ACB', rating: 'MA 15+' })!.fill).toBe(ratingPlaque({ category: 'PEGI', rating: '18' })!.fill)
  })

  it('draws an unknown board or rating in the neutral colour', () => {
    const none = ratingPlaque({ category: '', rating: 'T' })!
    expect(none.board).toBe('')
    expect(ratingPlaque({ category: 'BBFC', rating: '15' })).toMatchObject({ board: 'BBFC', fill: none.fill })
  })

  it('leaves a rating that would not fit to the text chip', () => {
    expect(ratingPlaque({ category: 'GRAC', rating: 'TESTING' })).toBeNull()
    expect(ratingPlaque({ category: 'ESRB', rating: '' })).toBeNull()
  })
})
