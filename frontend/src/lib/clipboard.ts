/**
 * One clipboard write path for the shell's copy actions (#461).
 *
 * Returns whether the write landed so the caller can say so, rather than
 * throwing into a click handler where an unhandled rejection would vanish.
 */
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    return false
  }
}
