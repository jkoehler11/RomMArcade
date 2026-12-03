/**
 * A uniformly random index into `total` items, or -1 when there is nothing to
 * pick.  Callers keep the result in a ref so a re-render or a query refresh
 * does not shuffle the featured game; only a fresh visit rolls a new one.
 */
export function randomIndex(total: number, rng: () => number = Math.random): number {
  if (!Number.isFinite(total) || total <= 0) return -1
  return Math.min(total - 1, Math.floor(rng() * total))
}
