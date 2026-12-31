/** An error's own words as a sentence that another one can follow. */
export function said(error: unknown): string {
  return (error instanceof Error ? error.message : String(error)).trim().replace(/[.\s]*$/, '.')
}
