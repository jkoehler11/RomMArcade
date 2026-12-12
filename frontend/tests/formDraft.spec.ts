/**
 * #279: a refused write sends a person to unlock elsewhere and come back, so
 * the draft has to survive the trip — but only while it is dirty.
 *
 * Two rows with opposite expectations, because a fix that keeps every draft
 * would present stale values as current, and a fix that keeps none turns the
 * remedy into a punishment:
 *   clean -> activation re-seeds from the source of truth
 *   dirty -> activation leaves the typed values alone
 */
import { describe, expect, it } from 'vitest'
import { useFormDraft } from '@/composables/useFormDraft'

describe('useFormDraft', () => {
  it('re-seeds a clean form on activation', () => {
    let saved = { url: 'http://a' }
    const draft = useFormDraft(() => ({ ...saved }))
    expect(draft.dirty.value).toBe(false)

    // The config changes while the person is elsewhere (an update, another tab).
    saved = { url: 'http://b' }
    draft.onActivate()
    expect(draft.values.value.url).toBe('http://b')
    expect(draft.dirty.value).toBe(false)
  })

  it('keeps a dirty form across activation, and says it is dirty', () => {
    const saved = { url: 'http://a' }
    const draft = useFormDraft(() => ({ ...saved }))
    draft.values.value.url = 'http://a-edited'
    expect(draft.dirty.value).toBe(true)

    draft.onActivate()
    // A refused save must not cost the edit; it is what makes the round trip
    // to Settings -> Big Picture a remedy rather than a punishment.
    expect(draft.values.value.url).toBe('http://a-edited')
    expect(draft.dirty.value).toBe(true)
  })

  it('reseed clears the dirty state after a successful save', () => {
    let saved = { url: 'http://a' }
    const draft = useFormDraft(() => ({ ...saved }))
    draft.values.value.url = 'http://b'
    saved = { url: 'http://b' }
    draft.reseed()
    expect(draft.dirty.value).toBe(false)
    expect(draft.values.value.url).toBe('http://b')
  })
})
