/**
 * #325: what the card says is data, not a template.
 *
 * A card's bullets describe what changed **since the version the person was
 * last on**, not since the previous release — a home upgrading from 0.20.5 to
 * 0.21.0 never saw the 0.20.6 card and still needs to be told why the app looks
 * different.  Keeping the bullets in a table makes that fall out of the data,
 * and gives the empty list a meaning: "this release changes nothing you can
 * see", which draws no card at all rather than a card about the card.
 *
 * A release without an entry here draws nothing, which is the failure this
 * shape is meant to have: a stale banner is worse than a missing one.
 */

/** One line on the card, and what the install has to have for it to matter. */
export interface Change {
  text: string
  /** Only for people who have Big Picture on — a PIN they do not have is noise. */
  bigPicture?: boolean
}

/** Keyed by the release that introduced the change. */
export const CHANGES: Record<string, Change[]> = {
  '0.20.6': [
    { text: 'A new layout: a sidebar, a cover grid, and a facts panel on the game page.' },
    { text: 'Kiosk mode is now Big Picture, with a proper 10-foot layout.', bigPicture: true },
    { text: 'Big Picture asks for your PIN again when it has been left alone.', bigPicture: true },
  ],
  // Designed, not shipped: listed here so the both-halves rule is exercised by
  // a row, and selected only by a build that is at 0.21.0 or later.
  '0.21.0': [
    { text: 'Big Picture is now a 10-foot shelf layout: Recently played, Installed and Platforms, one per screen, with LB/RB to switch and a key legend.' },
    { text: 'The PIN lock shows its ladder: how many tries are left and how long the next wait is.', bigPicture: true },
  ],
  // The pad release.  Both lines earn their place: the first describes a
  // controller that was invisible on the 0.21.0 build, the second a shelf that
  // could only be left with shoulder buttons.  A cabinet with Big Picture off
  // is not told about either.
  '0.21.1': [
    { text: 'A controller plugged in before Big Picture opens is now seen, so a cold-booted cabinet has its pad from the first press.', bigPicture: true },
    { text: 'The shelves answer to the arrows, so a pad without shoulder buttons can still switch between them.', bigPicture: true },
  ],
  // Both lines are true of this build: the two defects are the exit path's,
  // and 0.21.1's Python reader is unchanged here.
  '0.21.2': [
    { text: 'Hold B works on a cabinet with two controllers attached, instead of reading as a tap.', bigPicture: true },
    { text: 'Coming back to a minimised cabinet no longer opens the exit sheet by itself.', bigPicture: true },
  ],
  // Both lines are for every home, not only a cabinet: the close defect was on
  // every KDE Wayland desktop, and a home coming from 0.21.0 has seen neither.
  '0.21.3': [
    { text: 'The window now closes on KDE Wayland, from the titlebar or the compositor, instead of staying open.' },
    { text: 'Closing the window before the page loads exits cleanly instead of leaving a second browser tab and a process that would not end.' },
  ],
  // The 0.21.3 pre-release parked every close in the browser fallback, so a home
  // on 0.21.3 needs this line; a home coming from 0.21.0 reads it with 0.21.3's two.
  '0.21.4': [
    { text: 'Closing the window now exits the app, instead of opening a browser tab and leaving the process running.' },
  ],
  // One line, Big Picture only: the only change a person can see crossing
  // 0.21.4 -> 0.21.5 is in the cabinet.  The flag is a gate condition, not
  // styling: it keeps that crossing drawing no card on a desktop home, and it
  // is what makes the platform-row dispatch's card-items=3 right from
  // previous=0.21.0 (#394).  The Windows update flags and failure banner are in
  // this build but first run on a 0.21.5 -> 0.21.6 update, so they earn no line.
  '0.21.5': [
    { text: 'Every controller press now reaches Big Picture, instead of only the first, and Hold B is timed from the press itself.', bigPicture: true },
  ],
  // 0.21.6 is the UI batch.  The first line is for every home (the titlebar
  // close control is on every desktop window); the two cabinet lines are Big
  // Picture only.  Crossing from 0.21.5 with Big Picture off draws one item.
  '0.21.6': [
    { text: 'When the window does not close, the titlebar close button now says so instead of going quiet, and the confirm dialog keeps keyboard focus and closes on Escape.' },
    { text: 'Big Picture: the controller legend is down to Move · A play · B back · Hold B exit, and Exit is reachable with the arrows from the shelf strip.', bigPicture: true },
    { text: "Big Picture's PIN sheet shows the refusal above the keypad on small screens, counts a wait past a minute as m:ss, and shows a clock while the keypad is locked.", bigPicture: true },
  ],
  // The 0.21.6 pre-release clipped three PIN keys at 1024x600 with a two-line
  // refusal (#359); this is the fix-forward.  Big Picture only, so the crossing
  // from 0.21.5 still draws the one universal 0.21.6 line (card-items=1).
  '0.21.7': [
    { text: 'On a 1024x600 cabinet the PIN sheet now fits its whole keypad while a long lockout message is showing.', bigPicture: true },
  ],
  // The UI batch after 0.21.7: the RecompLauncher-shaped shell, the catalog
  // Library, the action menu and game page, the Downloads/Achievements/Updates
  // destinations, play time and troubleshooting.  Every line is visible on a
  // desktop home (no Big Picture flag), so a crossing from 0.21.5 draws one
  // 0.21.6 line plus these.
  '0.21.8': [
    { text: 'A new launcher-shaped layout: a collapsible sidebar, a catalog Library with filters, a reworked game page, and one action menu on every card and game page.' },
    { text: 'Downloads and Achievements are sidebar pages, and Updates moved into the sidebar with a launch notice.' },
    { text: 'Games show a Your Play Time card and offer Troubleshoot and Reset Play Time in their action menu.' },
    { text: 'Big Picture has its own sidebar button, Settings sits on one tab strip, and the top bar is trimmed back.' },
    { text: 'Jukebox playback names the missing GStreamer package instead of hanging, and Downloads can clear finished rows.' },
  ],
  // Suppressed: the 0.21.9 Python/pywebview artifact cannot open a frameless
  // window on a default home (Wayland, X11 without the experiment gate, or
  // Windows), so the topbar chrome and Restore state are invisible there.  The
  // one visible change a framed home gets is the rail wordmark, which ships in
  // 0.21.10; the chrome lines belong to the #272 Tauri cutover release, where
  // every desktop gets the frameless shell.  The release page explains the pass.
  '0.21.9': [],
  // The one change a framed 0.21.8 home sees: the global <=1280 rule no longer
  // hides the sidebar wordmark.
  '0.21.10': [
    { text: 'The sidebar keeps the RomMArcade wordmark on windows narrower than 1280 px.' },
  ],
  // Bugfix release: pywebview's opt-in frameless window now restores on a
  // second Maximize press and reads Restore while maximized (#446).  No
  // default framed home sees a change, so it draws no new card line.
  '0.21.11': [],
  // Superseded by 0.21.12: the GTK unmaximize fix (#450) and the immediate
  // install/uninstall button and focus-refresh fix (#449).  No default-home
  // card line: the controls live in the opt-in frameless window, and the
  // install-button fix changes timing rather than the surface.
  '0.21.12': [],
  // Tray/Activities release: closing the window backgrounds the app; uploads
  // join the Activities page and accept drops anywhere in the sheet; Flatpak
  // emulators detect again in the packaged app.
  '0.21.14': [
    { text: 'Closing the window now keeps RomMArcade running in the system tray so downloads, installs and uploads finish; click the tray icon to reopen it, or right-click to quit.' },
    { text: 'The Activities page now lists uploads alongside downloads, and files can be dropped anywhere in the Upload game sheet.' },
    { text: 'Flatpak emulators such as RetroArch are detected again in the packaged app.' },
  ],
  // Fix release: the About card shows the folder RomMArcade really uses and lays
  // out in two columns at desktop widths; the first close to the tray explains
  // where the window went.
  '0.21.15': [
    { text: 'The About page shows the folder RomMArcade keeps its data in, and its facts card sits in two columns at desktop widths.' },
    { text: 'The first time the window goes to the system tray, RomMArcade says it is still running there and how to bring it back or quit.' },
  ],
  // Big Picture session release: a game runs as a session with the cabinet
  // naming it, controllers are recognised by hardware type, list rows carry
  // metadata columns, and platform/emulator names draw their icon beside them.
  '0.21.16': [
    { text: 'Big Picture runs a game as a session: the launcher steps aside while the emulator runs, the cabinet shows which game is playing, and Start exits the game.', bigPicture: true },
    { text: 'Settings → Controllers shows the pads it detected and the bindings they use, and the Big Picture hints name the buttons on the pad that is connected.' },
    { text: 'The list view now has sortable metadata columns and keeps its actions column in reach while scrolling; platform and emulator names show their icon beside the text.' },
  ],
  // One line, Big Picture only: the timing card lives in Big Picture settings
  // and the lowered-window revoke is only visible on the save that ends the
  // unlock; a desktop home with Big Picture off sees neither (#291).
  '0.21.17': [
    { text: 'Big Picture settings has a cabinet timing card: how long an operator unlock lasts, and how long an untouched cabinet waits before returning to the shelf. Saving a shorter unlock ends the current one.', bigPicture: true },
  ],
  '0.21.18': [
    { text: "Update checks work again in the installed app. When an emulator's update feed can't be read, the Updates page says that check failed instead of listing it under Updated outside RomMArcade." },
    { text: "Jukebox Play uses this computer's GStreamer plugins, so it plays instead of locking up the window. When they're missing, Play stays disabled and the Jukebox names the packages to install." },
  ],
  // One line, Big Picture only: the PIN sheets are the cabinet's, and the
  // labels/glyph are visible on every unlock and every PIN change; a desktop
  // home with Big Picture off has no PIN sheet (#510).
  '0.21.19': [
    { text: "Big Picture's PIN sheet fills a dot for each digit you type, names each button by its action (Turn on, Set PIN, Continue), and shows a delete glyph on its last key instead of an X.", bigPicture: true },
  ],
  // Shipped with no user-visible change for promoted homes: #520's Jukebox
  // gate already worked in the published Python installs (the gap was the
  // Tauri sidecar only), and #517's cleared refusal shows only after a wrong
  // PIN is retyped.  The empty list is the point.
  '0.21.20': [],
  // Patch release: HTTPS feeds in the installed app, Big Picture launch
  // feedback and fullscreen lock, the Jukebox bar row/minimise, the emulator
  // badge, Windows frameless, and persistent What's New dismissal.
  '0.21.21': [
    { text: 'Emulator and update feeds work again in the installed app, instead of failing with a certificate error.' },
    { text: 'The game page shows the emulator that will launch the game beside Play, including when the platform uses Automatic.' },
    { text: 'The Jukebox bar can be minimised to a pill that restores without losing the queue.' },
    { text: "The What's New card stays dismissed after you click Got it, instead of coming back a few minutes later." },
    { text: 'Windows now opens frameless, with the window controls in the top bar.' },
    { text: 'In fullscreen the window controls are hidden until you leave fullscreen.' },
    { text: 'Big Picture stays fullscreen, and starting a game shows a starting overlay that clears when it launches, fails or times out.', bigPicture: true },
  ],
  // Empty on purpose: readers cross from the last promoted tag 0.21.20 and
  // draw the corrected 0.21.21 bullets above; nobody is on 0.21.21.
  '0.21.22': [],
  // The bar is fixed at the bottom of the window again; the minimise pill
  // from #526 stays.
  '0.21.23': [
    { text: 'The Jukebox bar sits at the bottom of the window again, with the minimise button that folds it into a pill.' },
  ],
  // #553, #521 and #551.  #507's renderer guard is Tauri-only and the published
  // assets stay pywebview until #272, so it has no line for a card reader here.
  '0.21.24': [
    { text: 'The last row of a page scrolls clear of the Jukebox bar, and the Activities tray and toasts sit above it when the bar wraps on a narrow window.' },
    { text: "When an emulator update check fails, the Updates page says it couldn't check the installed emulators, with the raw error under Details." },
    { text: "A cabinet that is already locked no longer shows 'Big Picture locked after inactivity' again every two minutes.", bigPicture: true },
  ],
  // Windows-only: the default 1440x900 form on a display narrower than 1440
  // opened past the screen edge with its controls out of reach (#558).
  '0.21.25': [
    { text: 'On a smaller Windows display the window now opens fully on screen with its window controls in reach, and a restored window reopens at the same size and position.' },
  ],
  // Empty on purpose: the 0.21.25 line becomes true for width on this build
  // (#562 fixed the 16 px restored-width shrink), a reader from 0.21.24 draws
  // it above, and nobody is on 0.21.25.
  '0.21.26': [],
  // Empty on purpose: PS2 save sync wrote memory cards to the folder PCSX2
  // never opens; only someone playing a PS2 game saw it, and the fix is in the
  // release notes rather than a card.
  '0.21.27': [],
  // The app rebuilt in Rust (#264).  The last line is for anyone who pointed a
  // browser at it: that copy has nothing to open after this update.
  '0.22.0': [
    { text: 'RomMArcade is rebuilt and no longer needs Python. Your servers, games, saves and settings are where they were.' },
    { text: 'The window controls now live in the top bar, which stays put while the page scrolls.' },
    { text: 'Collections load much faster, and covers show a placeholder until they arrive.' },
    { text: 'The minimized Jukebox sits in the bottom-right corner, with Activities above it.' },
    { text: 'RomMArcade now runs only in its own window. Opening it in a browser with rommarcade serve ended with 0.21.27.' },
  ],
  // 0.22.0 pinned the bar and the sidebar over a scrolling window, and
  // WebKitGTK drew them a frame or more late.
  '0.22.1': [
    { text: 'The top bar and sidebar no longer jump while a page scrolls.' },
  ],
  '0.23.0': [
    { text: 'Game pages open with the game\'s art across the whole top of the window.' },
    { text: 'The featured game on Home shows its wide art across the banner.' },
    { text: 'A game library past 5,000 games now shows every game.' },
    { text: 'The PIN sheet takes typed digits as soon as it opens.' },
  ],
  '0.24.0': [
    { text: 'Set up an arcade with your phone: scan the code it shows with the RomMArcade app and approve it there.' },
    { text: 'The phone app lists your linked arcades and scans an arcade\'s code from its menu.' },
    { text: 'A new install asks how you will play, Arcade or Desktop, in its own setup window. A controller works from the first screen.' },
    { text: 'Arcade opens in Big Picture every time RomMArcade starts. Change it in Settings → Kiosk.' },
    { text: 'On Android, games open in RetroArch from the Play Store instead of a black screen: RomMArcade gives RetroArch its own copy of the game.' },
    { text: 'On Android, PlayStation 2 games play in ARMSX2, or NetherSX2 if that is what you have.' },
    { text: 'An emulator that has no version for this system says so instead of offering an Install button that fails.' },
  ],
  '0.25.0': [
    { text: 'On Android, games for Dolphin, Flycast, DuckStation, PPSSPP, melonDS, Azahar and Eden now open from Play in the emulator you picked.' },
    { text: 'On Android, Dolphin saves sync: connect Dolphin\'s folder once and saves are restored before Play and uploaded when you return.' },
    { text: 'On Android, an emulator that installs from the Play Store or its own page says so and opens it, and Play asks for any permission it needs in a dialog and tries again.' },
    { text: 'The Saves tab follows the emulator you picked: on Android it names a save folder Android hides (like Flycast\'s) and still lists the copies in RomM.' },
    { text: 'Saves made in RetroArch\'s Flycast core, and cards RomM has named with a date tag, now show under their game.' },
    { text: 'In the BIOS manager each BIOS file shows its region beside its name, and a missing one can be downloaded from RomM right there.' },
  ],
  '0.25.1': [
    { text: 'The window reopens at the size and position you left it and comes back maximized if it was; on Wayland the desktop still decides where it sits.' },
    { text: 'A new install on a small screen now fits: the setup window shrinks to the display and its steps scroll.' },
    { text: 'On Android, far more platforms now have an emulator to play them with, and a game missing its core or BIOS says so on its page before Play.' },
  ],
  '0.26.0': [
    { text: 'RomMArcade now runs on a Mac, Apple silicon or Intel, with macOS 11 or newer.' },
    { text: 'Every page has been tidied, and on a phone nothing runs off the screen, upright or on its side.' },
    { text: 'On a game page, switching tabs keeps your place. Its score, your achievements and when you last played are under the title.' },
    { text: 'Pick several platforms and genres at once in the Library.' },
    { text: 'Big Picture shows the game you are on, plays it with A, and has its controls at the top.', bigPicture: true },
    { text: 'Setup picks up where you left it, and says what went wrong when a server or a sign-in fails.' },
    { text: 'Dreamcast memory cards made in RetroArch show under their game again and sync with RomM.' },
    { text: 'On Android, the Emulators page says where to sign in to RetroAchievements inside each emulator.' },
  ],
  '0.27.0': [
    { text: 'Link a phone to this machine from Settings, then Phone, and manage its games from the phone.' },
    { text: 'Pick a linked machine at the top of the phone app and Install, Play and Uninstall happen on that machine, along with its saves, emulators and BIOS files.' },
    { text: 'RomMArcade runs on Google TV: it starts in Big Picture, works with the remote and is set up with your phone.' },
    { text: 'Installed can be sorted by game size, largest first.' },
    { text: 'On KDE Plasma 6, games open on the monitor you chose, whichever emulator plays them.' },
    { text: 'RomMArcade has a new joystick icon.' },
  ],
  '0.28.0': [
    { text: 'On a computer, several people can sign in to the same RomM server under Settings, Server, Accounts, and switch from the sidebar. Each added account has its own play history and RetroArch saves; other emulators still share theirs.' },
    { text: 'RomMArcade asks before it uploads a save that belongs to another RomM account.' },
    { text: 'On a Steam Deck, far more games start on the first try and the controller is set up for you in most emulators.' },
    { text: 'The BIOS page checks Switch firmware and downloads it in one go.' },
    { text: 'Settings, Server shows what RomM lets this machine do, and what pairing again would add.' },
    { text: 'Games without wide art get a banner drawn from their console\'s controller.' },
    { text: 'On Linux, links such as Open in RomM now open in your browser.' },
  ],
  // The same app with EmuLibrary 1.11.0 bundled: nothing a player sees.
  '0.28.1': [],
  // The same app again, built where the macOS package can be made.
  '0.28.2': [],
  '0.29.0': [
    { text: 'Eight more emulators to install and play with, where your system has a version: Supermodel (Sega Model 3), shadPS4, Vita3K, Ruffle (Flash), EKA2L1 (N-Gage and Symbian), OpenBOR, Solarus and Visual Pinball.' },
    { text: 'Xbox 360 games can be played on Linux with Xenia.' },
    { text: 'RetroArch now covers NUON, HyperScan, Uzebox, Enterprise, Elektronika BK, Cassette Vision, P2000T and the Dreamcast VMU.' },
    { text: 'RPCS4 is no longer offered for PlayStation 4, because it can\'t be told which game to start. shadPS4 takes its place.' },
  ],
  '0.29.1': [
    { text: 'Games can be sent here from RomM: choose Install on device in a game\'s menu there. It needs RomM 5.4 and a paired machine; Settings, Server shows if this one is ready.' },
    { text: 'Big Picture comes back in front, full screen, when a game ends.', bigPicture: true },
    { text: 'Big Picture shows one platform at a time, with its installed games and the ones you can still install.', bigPicture: true },
    { text: 'In Big Picture, hold A on a platform or a game for its menu, which can also show what each controller button does.', bigPicture: true },
    { text: 'Big Picture takes themes: pick one in Settings, Kiosk, or make your own.', bigPicture: true },
    { text: 'RomM lists a newly paired machine by its own name instead of the server\'s.' },
  ],
  '0.30.0': [
    { text: 'Big Picture has a theme store: hold A on a platform and choose Themes to get a theme or switch between yours.', bigPicture: true },
    { text: 'Big Picture shows every platform with games in RomM, so you can install the first game of one from there.', bigPicture: true },
    { text: 'Big Picture plays a game\'s video when you stay on it, if RomM has one. Settings, Kiosk turns the videos or their sound on and off.', bigPicture: true },
    { text: 'Settings, Kiosk says when RomM can\'t get videos from ScreenScraper, and why.' },
  ],
  '0.31.0': [
    { text: 'The app has themes: pick one in Settings, Appearance, or get more from the store there.' },
    { text: 'Game pages play the game\'s video, if RomM has one.' },
    { text: 'In Big Picture, one game can have its own emulator: hold A on it and choose Emulator.', bigPicture: true },
    { text: 'Big Picture shows the whole video, just above the game\'s cover. Its lower part was hidden.', bigPicture: true },
  ],
  '0.32.0': [
    { text: 'Pinned games, sort order and layout stay after an update. On Linux, pins you lost come back.' },
    { text: 'Big Picture has a screensaver of game art or videos. Settings, Kiosk changes it or turns it off.', bigPicture: true },
    { text: 'In Big Picture, hold A on an installed arcade game and choose High scores to see its table.', bigPicture: true },
    { text: 'Big Picture no longer mutes the app each time you move to another game.', bigPicture: true },
    { text: 'On a TV, holding OK on the remote opens the menu in Big Picture.', bigPicture: true },
  ],
  '0.32.1': [
    { text: 'Big Picture\'s own menu has the screensaver: hold A on a platform and choose Screensaver.', bigPicture: true },
  ],
  '0.32.2': [
    { text: 'Emulators install on a new Ubuntu: the first install adds Flatpak, and your system asks for your password.' },
    { text: 'When an emulator can\'t be installed, its row says why and what to do.' },
    { text: 'Big Picture has a System menu, next to Exit: turn game videos on or off and set the screensaver. A locked cabinet asks for the PIN.', bigPicture: true },
    { text: 'On Linux, game videos that had sound but no picture, such as The Simpsons for arcade, show their picture.' },
  ],
  '0.32.3': [
    { text: 'Windows: emulators that winget installed have an Uninstall button. RetroArch and MAME do not.' },
    { text: 'Windows: PPSSPP is found after it is installed, and Cemu and MAME installs no longer say they failed.' },
    { text: 'Windows: Ruffle is installed with winget, so it gets updates.' },
  ],
  // The guides, and advice shown only when EmuLibrary is missing.
  '0.32.4': [],
  '0.33.0': [
    { text: 'Each RomM server has its own installed games, play time and save matches. Games installed before this update are on the server that was in use when it first started.' },
    { text: 'Big Picture can switch RomM accounts: open System, next to Exit, and choose Who\'s playing. It is there when several accounts are signed in.', bigPicture: true },
    { text: 'The first-run setup shows your library being read, and lets you pick a theme and how much the app moves. Settings, Run setup again opens it.' },
    { text: 'A save sync that failed is in the service log, under Settings, About.' },
  ],

  // Shipped with no user-visible change: a suppressed card, a release fixture
  // and a migration fix.  The empty list is the point (#325).
  '0.20.7': [],
  // One line, and it earns its place: a home coming from 0.20.6 or 0.20.7 has
  // been looking at this card over an empty window, and this is where it reads
  // why the window was empty and why it isn't now.  A home coming from 0.20.5
  // skips both releases; the second sentence is still true for it, so the line
  // is written about the releases, not about what the reader saw.
  '0.20.8': [
    { text: '0.20.6 and 0.20.7 drew this card instead of the page. The page draws now, with the card above it.' },
  ],
}

/**
 * The value the app writes (`domain/config.rs`) when it upgrades a config that
 * predates `ui.last_seen_version`.  `tests/changes.spec.ts` reads both files.
 */
export const MIGRATED_SEEN_VERSION = '0.20.5'

function parts(version: string): number[] | null {
  const cleaned = version.trim().replace(/^v/, '')
  if (!/^\d+(\.\d+)*$/.test(cleaned)) return null
  return cleaned.split('.').map(Number)
}

/** -1, 0 or 1; unparseable versions sort below everything so they select all. */
export function compareVersions(left: string, right: string): number {
  const a = parts(left)
  const b = parts(right)
  if (!a || !b) return a ? 1 : b ? -1 : 0
  for (let index = 0; index < Math.max(a.length, b.length); index += 1) {
    const one = a[index] ?? 0
    const other = b[index] ?? 0
    if (one !== other) return one < other ? -1 : 1
  }
  return 0
}

export interface ChangesQuery {
  previous: string
  current: string
  bigPicture?: boolean
}

/**
 * Every line this person has not been told yet, or `[]` when there is nothing
 * to say — a fresh install, the same version twice, or a release whose list is
 * empty.  The caller draws no card for `[]`.
 */
export function changesSince({ previous, current, bigPicture = false }: ChangesQuery): Change[] {
  const before = previous.trim()
  if (!before || !current.trim()) return []
  if (before === current.trim()) return []
  const picked: Change[] = []
  for (const [version, lines] of Object.entries(CHANGES)) {
    // Entries newer than the version they were on, and not newer than the one
    // running: an unreleased entry must not be shown by an older build.
    if (compareVersions(version, before) <= 0) continue
    if (compareVersions(version, current) > 0) continue
    for (const line of lines) {
      if (line.bigPicture && !bigPicture) continue
      picked.push(line)
    }
  }
  return picked
}
