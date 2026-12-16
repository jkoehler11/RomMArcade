# Kiosk mode

Kiosk mode turns a RomMArcade window into a cabinet: a wall of platforms, a wall
of covers, a Play button, and nothing else. Turning it off needs a four-digit
PIN.

## What it is, and what it is not

It is a front-door lock: on a cabinet, the person holding the joystick cannot
reconfigure the machine, install games, change the server, or reach Settings.
Every write route on the local service refuses the request while kiosk mode is
on; the page also hides the controls, but the refusal is what makes it a lock
(`curl` does not run JavaScript).

It is **not** a security boundary. Anyone who can read this computer's files can
edit `config.json` and remove the `kiosk` block, and the API is localhost-only
with no login of its own. If you need a real boundary, run the cabinet as a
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
- **An unlocked operator gets the app back.** The PIN sets a short-lived cookie;
  while it is valid, `/` opens normally so the machine can be repaired, and the
  cabinet page is still one click away in Settings, Kiosk. A restart re-locks.
- **Leaving kiosk** asks for the PIN and turns the mode off; the page then
  returns to the library app.
- **A launch that fails** says so in one sentence on the wall
  (`RetroArch stopped right after starting (exit 127).`). The argv and the child
  output are in `<data>/launcher.log`, where an operator can read them.

The service is still the gate. The page is the surface; `/api/config`,
`/api/install` and the rest answer 403 to a cabinet with no operator cookie,
whatever the page looks like.

## Turning it on and off

**From the app:** Settings, Kiosk.

1. **Set a 4-digit PIN.** Nothing is stored but a scrypt hash and a salt; the PIN
   never leaves the service and is never logged.
2. **Turn on kiosk mode.** It asks for the PIN again, then opens the cabinet view
   fullscreen.

**From a terminal:**

```bash
rommarcade kiosk                      # fullscreen, kiosk for this launch
rommarcade kiosk --platform nes,snes,gba
```

`--platform` writes the allowlist (the terminal is operator action: you own the
disk) and kiosk stays on for the life of that process. A launch flag can turn
kiosk *on*; it cannot turn a persisted kiosk *off* — that needs the PIN, exactly
like the app.

**Leaving:** the Exit button on the cabinet wall, the PIN, and the machine is a
normal desktop app again. The same unlock covers changing the PIN and turning
kiosk off in Settings, so there is one gate rather than three.

**Wrong PINs** are counted and persisted. Three free tries, then 30 seconds, two
minutes, ten minutes, thirty minutes. Power-cycling the cabinet is not a way
around it. The counter resets when the right PIN is entered.

## Attract mode

A cabinet nobody is touching should not sit on a game page. `kiosk.idle_seconds`
(default 120, `0` turns it off) returns the screen to the platform wall after
that long with no input — keyboard, pointer or gamepad. Any input cancels it.

## Deep links on a cabinet

RomM's Play button on a phone posts to `/api/deeplink`, and that write is allowed
while kiosk mode is on, because it is how a game starts from another device. On a
cabinet the link is taken as an instruction: an installed game launches, a game
that is not installed (or sits on a platform this cabinet does not show) is
refused with a message instead of opening a page that does not exist here.

## Fullscreen

**F11** toggles the window, in the app and on the cabinet page. It goes through the
service (`POST /api/window/fullscreen`) because in the desktop app the webview
window owns the screen, not the document — a page-level fullscreen would leave the
title bar behind on some backends. A kiosk launch starts fullscreen, and on a
cabinet F11 is allowed while kiosk is on: it changes no setting.

In a browser tab the service answers 409 ("the browser owns fullscreen") and the
key is left alone, which is what Chrome and Firefox do with F11 anyway. Settings,
Display has the same button, with F11 as its title.

## Driving it without a keyboard

A cabinet has a stick and a few buttons, so the cabinet view is built for that.
The prompt beside each action follows the controller hardware that is attached:
an Xbox pad shows A/B, a PlayStation pad shows Cross/Circle, a Switch pad shows
its labelled A/B, and an arcade joystick shows Stick, Button 1, Button 2 and
Start.

| Input | Does |
|---|---|
| D-pad / stick / arrow keys | move the focus ring to the nearest tile in that direction |
| A / Cross / Enter / Space / Button 1 | open the platform, or play the game |
| B / Circle / Escape / Backspace / Button 2 | back to the platform wall |
| LB / RB | switch shelves |
| Start alone | open the leave sheet; while a game runs, end the emulator |
| Select + Start held | open the leave sheet |
| `1` | open the leave sheet from a keyboard-clone arcade encoder |
| `Ctrl+Alt+Shift+Q` | open the leave sheet (a keyboard cabinet) |

A keyboard-clone arcade encoder's Button 1 (left Ctrl or Z) confirms and Button
2 (left Alt or X) goes back. The encoder's Start is the `1` key.

The PIN dialog is an on-screen numpad for the same reason: there is no keyboard
to summon.

### Starting and leaving a game

A game launched from Big Picture runs as a game session. The launcher window
steps out of the way while the emulator runs, the emulator gets the controller,
and the cabinet returns when the emulator exits. Press **Start** while the game
runs to end the emulator and come back to Big Picture. Settings, Controllers has
the switch for that gesture.

Settings, Controllers lists every controller this machine detects, the hardware
profile in use, the input for each action, and a layout override for hardware
the detector does not recognise. `automatic` follows what is plugged in; an
arcade joystick or a keyboard encoder can also be chosen by hand.

### The legend

The hint along the bottom names the input next to its action for the controller
in use:

- Xbox pad: `D-pad to move · A play · B back · Hold B exit`
- PlayStation pad: `D-pad to move · Cross play · Circle back · Hold Circle exit`
- Arcade stick: `Stick to move · Button 1 play · Button 2 back · Hold Button 2 exit`
- Keyboard: `Arrows to move · Enter to play · Esc to go back`

Exit is reachable by direction from the shelf strip and by click.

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
cores and overclocks. The table ships in `rommarcade/hardware.py`; the tier is
detected from `/proc/device-tree/model` and stored as a setting only when you
override it.

## Starting it at boot

A cabinet should boot into the wall with no desktop in the way. Two pieces, and
both ship in `packaging/`: `rommarcade.service` runs the service, `rommarcade-kiosk.service`
puts `cage` in front of `rommarcade kiosk` so the window is the whole screen.

```bash
mkdir -p ~/.config/systemd/user
cp packaging/rommarcade.service packaging/rommarcade-kiosk.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now rommarcade.service rommarcade-kiosk.service
```

They are separate on purpose: a renderer crash costs the screen, not the library,
and the PIN is checked by the service. `cage` needs the display devices, so on a Pi
that means `video` and `render` groups for the account that runs it.

A browser on top of `cage` also works, and is what the older note below describes.
With `cage` and Chromium (WebKitGTK is the slowest renderer available on a Pi):

```ini
# ~/.config/systemd/user/rommarcade-kiosk.service
[Unit]
Description=RomMArcade kiosk
After=graphical-session.target

[Service]
ExecStart=/usr/bin/cage -- /usr/bin/chromium --kiosk --app=http://127.0.0.1:8790/ \
  --noerrdialogs --disable-pinch --overscroll-history-navigation=0
Restart=always

[Install]
WantedBy=graphical-session.target
```

Run the service separately (`rommarcade serve --host 127.0.0.1` as its own unit)
so a Chromium crash does not take the library with it. The browser kiosk keeps
the PIN working: the dialog is drawn by the page, and the unlock is checked by
the service.

## Troubleshooting

- **The PIN dialog is not on screen.** It opens from the Exit button, from
  Start+Select on a gamepad, or `Ctrl+Alt+Shift+Q`.
- **"Kiosk mode is on. Enter the PIN to change anything."** in the log means a
  route refused a write; that is the lock working, not a failure.
- **Locked out.** Quit the app and delete the `kiosk` block from `config.json`
  (`rommarcade where` prints the directory). This is the documented way out and
  it is why kiosk mode is not a security boundary.
- **A platform vanished.** Settings, Platforms lists every platform with a
  "Show" checkbox; the hidden ones are dimmed.
