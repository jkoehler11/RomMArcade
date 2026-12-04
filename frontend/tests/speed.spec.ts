import { describe, expect, it } from 'vitest'
import { SpeedMeter } from '@/lib/speed'

const MB = 1024 * 1024

/**
 * The event stream a throttled link produces: a burst of buffered bytes, then
 * silence while the service writes them on.  `wire` is what the link really
 * carries; each cycle delivers a full cycle's worth of bytes in two quick
 * events and then stalls until the next cycle.
 */
function burstyEvents(wireBytesPerSecond: number, totalBytes: number, cycleMs = 100) {
  const events: { at: number; loaded: number }[] = []
  const perCycle = (wireBytesPerSecond * cycleMs) / 1000
  let loaded = 0
  let at = 0
  while (loaded < totalBytes) {
    const cycleBytes = Math.min(perCycle, totalBytes - loaded)
    for (let part = 0; part < 2; part += 1) {
      at += cycleMs / 8
      loaded += cycleBytes / 2
      events.push({ at, loaded })
    }
    at += (cycleMs * 3) / 4
  }
  return events
}

function instanceRate(events: { at: number; loaded: number }[]): number[] {
  const rates: number[] = []
  for (let i = 1; i < events.length; i += 1) {
    const span = events[i].at - events[i - 1].at
    if (span > 0) rates.push(((events[i].loaded - events[i - 1].loaded) * 1000) / span)
  }
  return rates
}

describe('SpeedMeter', () => {
  it('reports nothing until there is enough history to average', () => {
    const meter = new SpeedMeter()
    expect(meter.push(0, 0)).toBe(0)
    expect(meter.push(4 * MB, 100)).toBe(0)
    expect(meter.push(8 * MB, 300)).toBe(0)
  })

  it('reads the link rate through bursts that a per-event delta calls 200 MB/s', () => {
    const wire = 77 * MB
    const events = burstyEvents(wire, 800 * MB)
    const spikes = instanceRate(events)
    expect(Math.max(...spikes)).toBeGreaterThan(200 * MB)

    const meter = new SpeedMeter()
    const rates = events.map((event) => meter.push(event.loaded, event.at))
    const settled = rates.slice(Math.floor(rates.length / 2))
    const worst = Math.max(...settled)
    const best = Math.min(...settled)
    expect(worst).toBeLessThan(wire * 1.1)
    expect(best).toBeGreaterThan(wire * 0.9)
  })

  it('counts a repeated count as time passing, not as stalled history', () => {
    const meter = new SpeedMeter()
    meter.push(0, 0)
    meter.push(20 * MB, 1000)
    // The same count a second later is 20 MB over two seconds, not over one.
    expect(meter.push(20 * MB, 2000)).toBeCloseTo(10 * MB, -4)
  })

  it('falls to zero once the bytes stop for a whole window', () => {
    const meter = new SpeedMeter()
    meter.push(0, 0)
    meter.push(40 * MB, 1000)
    expect(meter.push(40 * MB, 3000)).toBeGreaterThan(0)
    expect(meter.push(40 * MB, 4200)).toBe(0)
  })

  it('forgets the old transfer on reset', () => {
    const meter = new SpeedMeter()
    meter.push(0, 0)
    meter.push(40 * MB, 1000)
    meter.reset()
    expect(meter.push(0, 2000)).toBe(0)
    expect(meter.push(40 * MB, 2100)).toBe(0)
  })

  it('ignores a count that goes backwards', () => {
    const meter = new SpeedMeter()
    meter.push(0, 0)
    meter.push(30 * MB, 1000)
    expect(meter.push(10 * MB, 1100)).toBeGreaterThan(0)
  })
})
