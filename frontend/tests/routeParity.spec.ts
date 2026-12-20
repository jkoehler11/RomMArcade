/**
 * #297: the fixture's consumer half.
 *
 * `tests/fixtures/lock_routes.json` is generated from a live dispatch
 * (`tests/fixtures/generate_lock_routes.py`) and asserted there; this file reads
 * the same fixture and checks the **field each caller reads** exists at the
 * level it is sent.
 *
 * The defect this exists for: #294's route answered `lock.authorized`, the type
 * said `authorized?`, and `relock()` read top-level — every test passed and the
 * caller never saw the fact. A row that only asserts "the route answered" cannot
 * catch that; a row that names the field the caller reads can.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

interface RouteEntry {
  method: string
  path: string
  status: number
  body: Record<string, unknown>
}

const fixture = JSON.parse(
  readFileSync(resolve(__dirname, '../../src-tauri/tests/fixtures/lock_routes.json'), 'utf8'),
) as Record<string, RouteEntry>

/** Every route in the family, so a new one without a fixture entry fails here. */
const ROUTES = [
  'lock.status',
  'lock.kiosk.status',
  'lock.unlock',
  'lock.lock',
  'lock.refusal.1',
  'lock.refusal.2',
  'lock.refusal.3',
  'lock.refusal.locked',
  'lock.enable.gate',
  'lock.pin.gate',
  'lock.disable.wrong',
  'gate.config',
  'config.save',
]

/** The nested object the cabinet reads a session fact from. */
const lockBody = (entry: RouteEntry) => entry.body.lock as Record<string, unknown> | undefined

describe('lock route fixture: the caller reads what the route sends', () => {
  it('has an entry for every route in the family', () => {
    for (const name of ROUTES) {
      expect(fixture[name], `no fixture entry for ${name}`).toBeTruthy()
    }
    expect(Object.keys(fixture).sort()).toEqual([...ROUTES].sort())
  })

  it('sends the session fact where relock() reads it', () => {
    // `relock()`: result.lock.authorized ?? result.kiosk.authorized
    for (const name of ['lock.unlock', 'lock.lock', 'lock.status']) {
      const entry = fixture[name] as RouteEntry
      expect(lockBody(entry), `${name} has no lock object`).toBeTruthy()
      expect(lockBody(entry)?.authorized, `${name}: lock.authorized absent`).toBe('bool')
      expect(entry.body.kiosk, `${name} has no kiosk alias`).toBeTruthy()
    }
  })

  it('sends the lock state a config save produced, where the timing card reads it', () => {
    // The card reads `answer.lock` from the save response (#291): authorized,
    // plus the two stored timing values so the field settles on what was kept
    // rather than on what was typed.
    const entry = fixture['config.save'] as RouteEntry
    expect(entry.status).toBe(200)
    const lock = lockBody(entry)
    expect(lock, 'config.save has no lock object').toBeTruthy()
    expect(lock?.authorized, 'config.save: lock.authorized absent').toBe('bool')
    expect(lock?.unlock_minutes, 'config.save: lock.unlock_minutes absent').toBe('number')
    expect(lock?.idle_seconds, 'config.save: lock.idle_seconds absent').toBe('number')
    expect(entry.body.kiosk, 'config.save has no kiosk alias').toBeTruthy()
  })

  it('carries the fields the PIN sheet renders', () => {
    const first = fixture['lock.refusal.1'] as RouteEntry
    expect(first.body.error).toBe('str')
    expect(first.body.attempts_left).toBe('number')

    // Third attempt: no count, and `retry_after` is the whole answer.
    const third = fixture['lock.refusal.3'] as RouteEntry
    expect(third.body.attempts_left).toBeUndefined()
    expect(third.body.retry_after).toBe('number')

    // Locked out: same shape, from the other route branch.
    const locked = fixture['lock.refusal.locked'] as RouteEntry
    expect(locked.status).toBe(429)
    expect(locked.body.attempts_left).toBeUndefined()
    expect(locked.body.retry_after).toBe('number')
  })

  it('answers one gate body, on every gated route', () => {
    // The config gate is the refusal a person meets most, and `kiosk` is the
    // handover flag an older bundle reads. `lock` stays the session object, so
    // no key has two types and a caller cannot read `undefined` from `true`.
    for (const name of ['gate.config', 'lock.enable.gate', 'lock.pin.gate']) {
      const entry = fixture[name] as RouteEntry
      expect(entry.status).toBe(403)
      expect(entry.body.kiosk).toBe('bool')
      // The flag with no reader was deleted rather than kept for a someday.
      expect(entry.body.pinRequired).toBeUndefined()
      expect(entry.body.lock, `${name} carries a lock object`).toBeUndefined()
    }
    // The exit route is a guess, not an invitation.
    const exit = fixture['lock.disable.wrong'] as RouteEntry
    expect(exit.status).toBe(401)
    expect(exit.body.attempts_left).toBe('number')
    expect(exit.body.kiosk).toBeUndefined()
  })

  it('never sends a session fact on a refusal', () => {
    // #295 made this deliberate: `authorized: false` on a refusal is an answer
    // about the lock rather than a failed attempt, and a cabinet would render it.
    for (const name of ['lock.refusal.1', 'lock.refusal.2', 'lock.refusal.3', 'lock.refusal.locked']) {
      const body = (fixture[name] as RouteEntry).body
      expect(body.lock, `${name} carries a lock object`).toBeUndefined()
      expect(body.kiosk, `${name} carries a kiosk object`).toBeUndefined()
      expect(body.authorized, `${name} carries authorized`).toBeUndefined()
    }
  })
})
