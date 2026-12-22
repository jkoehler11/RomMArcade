/**
 * Where each Android emulator keeps its own RetroAchievements sign-in.
 *
 * On a computer EmuLibrary writes the account into the emulators' settings.
 * Android hides those files from every other app, so there the person signs in
 * inside the emulator.  Only menus confirmed in the emulator's own docs or a
 * current guide are spelled out; the rest name the settings screen.
 */
const WHERE: Record<string, string> = {
  retroarch: 'In RetroArch, open Settings → Achievements, turn Achievements on and enter your account.',
  ppsspp: 'In PPSSPP, open Settings → Tools → RetroAchievements.',
  duckstation: 'In DuckStation, open the menu, then App Settings → Achievements.',
  dolphin: 'Look for Achievements in Dolphin\'s settings. It needs Dolphin 2512 or newer.',
}

export function androidSignInStep(id: string, name?: string): string {
  return WHERE[id] || `Look for RetroAchievements in ${name || id}'s settings.`
}
