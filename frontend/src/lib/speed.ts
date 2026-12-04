/**
 * Bytes per second for a progress stream that arrives in bursts.
 *
 * XHR's `progress` events are not evenly spaced. The browser hands a whole
 * socket buffer over at once — sometimes several megabytes in a few
 * milliseconds — and then reports nothing while the local service writes that
 * piece on to RomM. Dividing one event's delta by the gap before it measures
 * the burst, not the transfer, so a 77 MB/s link reads as 250 MB/s. Averaging
 * over a trailing window follows the bytes instead of the events, and settles
 * on the rate the wire is really carrying.
 */
export class SpeedMeter {
  private samples: { at: number; loaded: number }[] = []

  constructor(
    /** How far back a rate is measured: long enough to span a burst and a stall. */
    private readonly windowMs = 2500,
    /** No rate is reported until the samples span this much time. */
    private readonly settleMs = 600,
  ) {}

  /** Forget every sample, for a new transfer on the same row. */
  reset(): void {
    this.samples = []
  }

  /**
   * Feed a cumulative byte count and when it arrived.  Returns bytes/second,
   * or 0 until there is enough history to mean anything.
   */
  push(loaded: number, at: number = Date.now()): number {
    const bytes = Number(loaded)
    const when = Number(at)
    if (!Number.isFinite(bytes) || !Number.isFinite(when) || bytes < 0) return this.rate()

    const last = this.samples[this.samples.length - 1]
    if (last && when <= last.at) {
      // Two events inside one millisecond: that instant carries the larger count.
      if (bytes > last.loaded) last.loaded = bytes
      return this.rate()
    }
    this.samples.push({ at: when, loaded: bytes })
    const floor = when - this.windowMs
    // Keep one sample at or before the window's edge so the span covers it.
    while (this.samples.length > 1 && this.samples[1].at <= floor) this.samples.shift()
    return this.rate()
  }

  private rate(): number {
    if (this.samples.length < 2) return 0
    const first = this.samples[0]
    const last = this.samples[this.samples.length - 1]
    const span = last.at - first.at
    if (span < this.settleMs) return 0
    return Math.max(0, ((last.loaded - first.loaded) * 1000) / span)
  }
}
