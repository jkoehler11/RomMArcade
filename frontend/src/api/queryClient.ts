import { QueryClient } from '@tanstack/vue-query'

/**
 * One cache policy for both entry points.  The cabinet keeps the same defaults
 * as the library: a focus refetch on a TV is noise, and one retry covers a
 * service that is restarting.
 */
export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        gcTime: 5 * 60_000,
        retry: 1,
        refetchOnWindowFocus: false,
      },
    },
  })
}
