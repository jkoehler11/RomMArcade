import type { QueryClient } from '@tanstack/vue-query'
import { keys } from '@/api/keys'

/**
 * Drop every cached answer that embeds an emulator mapping.
 *
 * Installing or removing an emulator, or a libretro core, changes
 * `launcher_ready`/`core_ready` on the platform row and on every game page.
 * The game detail lives in its own `['rom', id]` entry with a 30 s stale time,
 * so a core installed from the emulator panel would leave the game page
 * promising the core is still missing until that entry expired.  RomM's game
 * metadata did not change, so only the mapping-bearing answers go.
 */
export function invalidateEmulatorState(queryClient: QueryClient): void {
  void queryClient.invalidateQueries({ queryKey: keys.romRoot })
  void queryClient.invalidateQueries({ queryKey: keys.platforms })
  void queryClient.invalidateQueries({ queryKey: keys.emulation })
}
