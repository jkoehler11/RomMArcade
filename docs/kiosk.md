# Kiosk mode

**Big Picture** is RomMArcade for a TV, a cabinet or a Steam Deck: one platform at a time, full screen, all of it from
a controller. **Kiosk mode** is Big Picture with a lock. It shows the games and nothing else, and leaving it needs a
four-digit PIN.

- To use Big Picture, press **Big Picture** at the bottom of the sidebar, or run `rommarcade bigpicture`. To open in it
  every time, choose **Arcade** in **Settings → Kiosk**.
- To lock it, [set a PIN and turn on Kiosk mode](#turning-it-on-and-off).

## What it is, and what it is not

It is a front-door lock: on a cabinet, the person holding the joystick cannot
reconfigure the machine, install games, change the server, or reach Settings.
Every write route on the local service refuses the request while kiosk mode is
on; the page also hides the controls, but the refusal is what makes it a lock
(`curl` does not run JavaScript).

It is **not** a security boundary. Anyone who can read this computer's files can
edit `config.json` and [take the lock out](#locked-out). RomMArcade's own server answers only its own window on this
computer, and has no login of its own. If you need a real boundary, run the cabinet as a
separate OS user with a locked display session and a read-only config directory.

It is also not a lock on RomM. RomM's own permissions, collections and age
limits still decide what the *library* contains; see "Content, not capability"
below.

The cabinet screen itself is **Big Picture**, and it is not locked by itself: the
**Big Picture** button in the lower-left sidebar opens it directly with no PIN, and its
**Exit** button returns to the library app. Kiosk mode is what puts the PIN lock on
that screen, and it lives only under Settings → Kiosk; enabling it still requires a
PIN, and a kiosk-locked machine keeps its PIN rules even if the Big Picture link is
typed by hand.

## The two screens

**Platforms.** One platform fills the screen, and left and right go to the one before and the one
after. They stand in the order they were first sold, so a shelf starts with the Atari 2600 and ends
with the Switch. Every platform with games in RomM is there. One with nothing installed on this
device says how many games it has to install, and opens on them. Recently played and All games come after the
last platform.

**Games.** Opening a platform lists its games. The highlighted game's banner fills most of the screen, with
its cover, rating, release year, developer, genre, players and summary along the bottom. The platform's
own picture is behind the list. Left and right change the platform here too.

A platform has two tabs: **Installed**, where pressing a game starts it, and **Not installed**, with the
rest of the platform's games in RomM, where pressing a game installs it. The row shows how far the install
is. Recently played and All games hold installed games only, so they have no tabs.

**Videos.** Stay on a game for a second and a half and its video plays over the banner, if RomM has one. It
stops when you move on, open a menu or start a game. The [System menu](#the-system-menu) and Settings, Kiosk turn videos
off; Settings, Kiosk also turns their sound on. A video whose picture this computer can't decode doesn't play.
On Linux, muting or unmuting RomMArcade in the desktop's volume control holds for the next videos too, until the app closes.

RomM doesn't collect videos by default, because they take a lot of space. To get them from ScreenScraper, add
`video_normalized` (smaller files) or `video` to `scan.media` in RomM's `config.yml` and scan again. RomM also
imports the videos ES-DE and LaunchBox have saved. RomMArcade streams them from RomM and keeps no copy. It
plays `mp4`, `m4v` and `webm` files. On Linux it needs the same GStreamer plugins as the Jukebox, with an
H.264 decoder, and Settings, Kiosk says when they are missing. It also says when RomM can't use
ScreenScraper.

**Menus.** Holding A (or Enter, or the right mouse button) on a platform or a game opens its menu:

- **A game:** play or install it, see its high scores, add it to favorites or Play Next, choose its emulator, see the controller
  layout, uninstall it. The emulator is for that game only, on this device; **Same as the platform** undoes it.
  Uninstalling asks first.
- **A platform:** open either tab, play a random game, choose the emulator, see the controller layout, choose
  Big Picture's theme or get one from the [theme store](themes.md), set the [screensaver](#screensaver).

**Controller layout** fills the screen with a picture of the controller in use and what each button does, in
that platform's games and in Big Picture. It shows the usual layout, so buttons changed in an emulator are
not in it. Platforms whose games differ too much, such as arcade boards, show Big Picture's buttons only.

On a TV without a controller it shows the remote, with what it does in RetroArch's usual setup: the arrows are
the D-pad, OK is Start and Back is the right face button, such as A on the NES. It also names the buttons a
remote can't press.

**High scores** is in the menu of an installed arcade game that hi2txt can read. It fills the screen with the game's
table, and LB and RB go through the tables of a game that keeps several. The entry is gray while there is nothing to
show, and says why: no score saved yet, or hi2txt is missing. [Highscores](game-page.md#highscores) has the set-up.

A cabinet locked with a PIN shows only installed games, and the platforms that have some. Its menus have Play, High scores and Controller layout, but
nothing that installs, removes or changes anything.

### The System menu

**System**, next to Exit at the top right, has what Big Picture itself does: **Game videos** on or off, and the
[screensaver](#screensaver). With a controller, go up to Exit and then left. B goes back one menu.

With [several RomM accounts](saves.md#several-accounts-on-one-machine) signed in, **Who's playing** is there too, and
switches between them. Accounts are added in the app, under Settings, Server.

A cabinet locked with a PIN asks for it first. The PIN opens this menu only: the shelf behind it stays locked, and the
cabinet locks again when the menu closes, when nobody touches it, or when the screensaver starts.

The dates are RomMArcade's own table of first releases. A platform without one comes last, by name. A
theme can change a date, and everything else about how the screens look: see [themes.md](themes.md).

## The cabinet page

Kiosk mode is a page, not a state of the library app: `/kiosk` serves
`web/kiosk.html`, whose entry only pulls the cabinet view and its player
helpers. It never loads the library bundle, the settings, the download tray or
the save-sync code. A Pi should not parse the whole shelf in order to start a
game, and a cabinet has no use for any of it.

What follows from that:

- **A locked cabinet boots onto `/kiosk`.** Loading `/` — from a bookmark, from
  the desktop window, from RomM's Play button — hands over to the cabinet page.
  There is no route in the app that a locked cabinet can reach.
- **An unlocked operator gets the app back.** The PIN unlocks the app for 10 minutes, and using it starts the 10
  minutes again. While it is unlocked, `/` opens normally so the machine can be repaired, and the cabinet page is still
  one click away in Settings, Kiosk. The time is `lock.unlock_minutes`, from 1 to 240. Nothing about it is saved, so a
  restart locks the cabinet again.
- **Leaving kiosk** asks for the PIN and turns the mode off; the page then
  returns to the library app.
- **A launch that fails** says so in one sentence on the screen
  (`RetroArch stopped right after starting (exit 127).`). The argv and the child
  output are in `<data>/launcher.log`, where an operator can read them.

The app behind the page is the gate, not the page. It refuses settings, installs
and the rest until the PIN is entered, whatever the page looks like.

## Turning it on and off

**From the app:** Settings, Kiosk.

1. **Set a 4-digit PIN.** Nothing is stored but a scrypt hash and a salt; the PIN
   never leaves this computer and is never logged.
2. **Turn on kiosk mode.** It asks for the PIN again, then opens the cabinet view
   fullscreen.

**From a terminal:**

```bash
rommarcade kiosk                      # fullscreen, kiosk for this launch
rommarcade kiosk --platform nes,snes,gba
```

With no RomM server set up yet and no PIN, this opens the setup full screen first and the cabinet
when it is done. With a PIN, the cabinet page says there is no server, and nothing can be set up
from it. `rommarcade bigpicture` opens Big Picture the same way, without the lock. `--kiosk` and
`--bigpicture` work too.

`--platform` writes the allowlist (the terminal is operator action: you own the
disk) and kiosk stays on for the life of that process. A launch flag can turn
kiosk *on*; it cannot turn a persisted kiosk *off* — that needs the PIN, exactly
like the app.

**Leaving:** the Exit button at the top right, the PIN, and the machine is a
normal desktop app again. The same unlock covers changing the PIN and turning
kiosk off in Settings, so there is one gate rather than three.

**Wrong PINs** are counted, and the count is saved. The first two cost nothing. After the third you wait 30
seconds, after the fourth two minutes, after the fifth ten minutes, and after every one from then on thirty. Power-cycling the cabinet is not a way
around it. The counter resets when the right PIN is entered.

## Screensaver

After five minutes without input, Big Picture goes through the installed games in random order, one full-screen banner at
a time. A game without a banner shows its cover. Any button, key, click or mouse movement ends it, and does nothing
else. It never starts while a game runs or starts.

Hold A on a platform and choose **Screensaver** to pick what is shown (game art, game videos, or nothing) and the wait,
from one minute to an hour. The [System menu](#the-system-menu) and Settings, Kiosk have the same choices. On a cabinet locked with a PIN
they are in the System menu only. Videos
play to their end, with sound if **Play their sound** is on. Games without a video are left out, unless none has one.
A computer that can't play videos shows the art instead.

## Attract mode

A cabinet nobody is touching should not sit on a game page. `lock.idle_seconds`
(default 120, `0` turns it off) returns the screen to the platforms after
that long with no input — keyboard, pointer or gamepad. Any input cancels it.

## Deep links on a cabinet

A `rommarcade://` link opened on the cabinet is allowed while kiosk mode is on. On a
cabinet the link is taken as an instruction: an installed game launches, a game
that is not installed (or sits on a platform this cabinet does not show) is
refused with a message instead of opening a page that does not exist here.

## Fullscreen

**F11** toggles the window, in the app and on the cabinet page. It is
the window that goes fullscreen, because the window owns the screen, not the document — a page-level fullscreen would leave the
title bar behind on some backends. A kiosk launch starts fullscreen, and on a
cabinet F11 is allowed while kiosk is on: it changes no setting.

## Driving it without a keyboard

A cabinet has a stick and a few buttons, so the cabinet view is built for that.
The prompt beside each action follows the controller hardware that is attached:
an Xbox pad shows A/B, a PlayStation pad shows Cross/Circle, a Switch pad shows
its labelled A/B, and an arcade joystick shows Stick, Button 1, Button 2 and
Start.

| Input | Does |
|---|---|
| Left / right | the platform before or after, on both screens |
| Up / down | move through the games; up from the top reaches the tabs, then Exit, with System to its left |
| A / Cross / Enter / Space / Button 1 | open the platform, or play or install the game |
| Hold A / Cross / Enter / Button 1 | the menu of the platform or the game |
| B / Circle / Escape / Backspace / Button 2 | back to the platforms |
| Hold B / Circle / Button 2 | leave Big Picture, or open the leave sheet on a locked cabinet |
| LB / RB, `[` / `]` | the other tab; ten games at a time where there are no tabs; the platform before or after on the platforms |
| Page Up / Page Down | ten games at a time in a list; the platform before or after otherwise |
| Start alone | open the leave sheet; while a game runs, end the emulator (off on a Steam Deck) |
| Select + Start held | open the leave sheet |
| `1` | open the leave sheet from a keyboard-clone arcade encoder |
| `Ctrl+Alt+Shift+Q` | open the leave sheet (a keyboard cabinet) |

Hold a direction to keep moving. Holding A takes half a second, and holding B a little longer.

On Linux the app reads the controllers itself, because the page's engine does not know every
one of them. That leaves two keys in `config.json`, for a controller it does not pick up:
`"web": {"pad": {"device": "Some USB Gamepad"}}` reads only the device whose name contains that
text, and `"bridge": false` hands the job back to the engine.

A keyboard-clone arcade encoder's Button 1 (left Ctrl or Z) confirms and Button
2 (left Alt or X) goes back. The encoder's Start is the `1` key.

The PIN dialog is an on-screen numpad for the same reason: there is no keyboard
to summon.

### Starting and leaving a game

A game launched from Big Picture runs as a game session. The launcher window
steps out of the way while the emulator runs, the emulator gets the controller,
and the cabinet is back in front, full screen, when the emulator exits. Press
**Start** while the game runs to end the emulator and come back to Big Picture. Settings, Controllers has
the switch for that gesture, **Start exits the running game**. On a Steam Deck it is
off unless you turn it on, so Start goes to the game.

Settings, Controllers lists every controller this machine detects, the hardware
profile in use, the input for each action, and a layout override for hardware
the detector does not recognise. `automatic` follows what is plugged in; an
arcade joystick or a keyboard encoder can also be chosen by hand.

### The legend

The hint along the bottom names the input next to its action for the controller
in use. In a list of games:

- Xbox pad: `D-pad to move · A play · Hold A menu · B back · Hold B exit`
- PlayStation pad: `D-pad to move · Cross play · Hold Cross menu · Circle back · Hold Circle exit`
- Arcade stick: `Stick to move · Button 1 play · Hold Button 1 menu · Button 2 back · Hold Button 2 exit`
- Keyboard: `Arrows to move · Enter to play · Hold Enter for menu · Esc to go back`

On the platforms it says `D-pad to change platform · A open · Hold A menu · Hold B exit`.

Exit is reached with up, and by click.

## What the cabinet shows

Settings, Kiosk has a per-platform allowlist. An empty list means every platform
this device shows; picking some makes it an allowlist, so a platform added to
RomM later does not appear on the cabinet by itself.

Settings, Platforms has the per-device hide list, which is a different question:

| Question | Where it lives |
|---|---|
| "may this cabinet offer Saturn?" | RomMArcade: kiosk allowlist + hidden platforms |
| "may this account see adult titles?" | RomM: permission groups, collections, age limits |

RomM hides by *user*, so using it to hide Saturn would hide Saturn on your
desktop too. Keep the two apart.

A platform that is hidden or not on the allowlist is gone from every read path:
the platform list, the shelves, search, Continue playing, the game page (`404`)
and Play (`404`). An old bookmark or a RomM Play link cannot walk the cabinet
onto a platform the operator turned off.

## Suggested hides for weak hardware

Settings, Platforms shows each platform's tier and offers a button that
pre-selects the ones that look too heavy for this machine. It is a suggestion
with a checkbox: nothing is hidden until you confirm, because a silent filter is
indistinguishable from a missing library.

| Tier | Roughly |
|---|---|
| `pi4` | 2D consoles and handhelds, PlayStation 1, arcade |
| `pi5` | adds N64, Dreamcast, PSP, DS, Saturn |
| `desktop` | everything the active provider supports |

These are *emulator* limits, not RomMArcade limits, and they move with RetroArch
cores and overclocks. The tier is
detected from `/proc/device-tree/model` and stored as a setting only when you
override it.

## Starting it at boot

A cabinet should boot into Big Picture with no desktop in the way.
`packaging/rommarcade-kiosk.service` puts `cage` in front of `rommarcade kiosk`, so the window is the
whole screen. Put the AppImage, or a link to it, at `~/.local/bin/rommarcade`, then:

```bash
mkdir -p ~/.config/systemd/user
cp packaging/rommarcade-kiosk.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now rommarcade-kiosk.service
loginctl enable-linger "$USER"     # start at boot, without a login
```

On Debian and Raspberry Pi OS, `sudo apt install cage xwayland` supplies it. A minimal system also needs the
packages in the [README's Raspberry Pi notes](../README.md#1-install).

`cage` needs the display devices, so on a Pi that means the `video` and `render` groups for the
account that runs it.

A cabinet set up before 0.22 also has `rommarcade.service`, or a browser pointed at port 8790. Both
used the background service that ended with 0.21.27: run
`systemctl --user disable --now rommarcade.service` and use the unit above.

## Troubleshooting

- **The PIN dialog is not on screen.** It opens from the Exit button, from
  Start+Select on a gamepad, or `Ctrl+Alt+Shift+Q`.
- **"Kiosk mode is on. Enter the PIN to change anything."** in the log means a
  route refused a write; that is the lock working, not a failure.
- **You forgot the PIN.** See [Locked out](#locked-out).
- **A platform vanished.** Settings, Platforms lists every platform with a
  "Show" checkbox; the hidden ones are dimmed.

### Locked out

If nobody knows the PIN, take the lock out of the settings file:

1. Quit RomMArcade. If a service starts it, stop the service first:
   `systemctl --user stop rommarcade-kiosk.service`.
2. Open `config.json`. `rommarcade where` prints its folder.
3. Delete two sections, `"lock"` and `"kiosk"`, each with everything between its braces. `"kiosk"` is a copy for
   versions up to 0.20. If you leave either one, the PIN comes back from it.
4. Start RomMArcade. There is no PIN now, and Kiosk mode is off.

`rommarcade kiosk` still locks the run it starts, so start it without that, or set a new PIN first.
