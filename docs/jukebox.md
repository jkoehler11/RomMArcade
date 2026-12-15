# Jukebox

The Jukebox plays every soundtrack on your RomM server as one collection, the way
RomM's own Jukebox does. Tracks live in a `soundtrack/` folder next to a game:

```
roms/dreamcast/jet grind radio/
├─ Jet Grind Radio (USA).chd
└─ soundtrack/
   ├─ 1-01 - Let Mom Sleep.flac
   └─ 1-02 - Sweet Soul Brother.flac
```

RomM reads each file's tags when it scans: title, artist, album, genre, year,
track, disc and duration, plus the embedded cover. RomMArcade shows what RomM
knows, and can fix the tags before RomM ever sees them.

<p align="center">
  <img src="images/readme-jukebox.png" alt="The Jukebox with a track playing and the player bar open" width="100%">
</p>

## Browsing

| View | What it groups by |
| --- | --- |
| **Games** | the game a track belongs to — the jukebox's album list |
| **Albums** | the album tag |
| **Artists** | the artist tag |
| **Platforms** | the platform of the game |
| **Playlists** | playlists saved on RomM |
| **Starred** | whatever you have starred |

The header counts tracks, games and total minutes. The search box filters titles,
artists and albums. Playing from a list builds a queue; the player bar stays at the
bottom of the window across pages, and the queue, position, volume and whether the
bar is open are remembered per browser — close it and it stays closed on the next
start, even though the queue is still there to reopen from the Jukebox page.

## Playback and the operating system

The player hands the current track to the OS, so the media keys and the desktop's
media widget work:

- **Linux** — RomMArcade publishes `org.mpris.MediaPlayer2.rommarcade` on the
  session bus. KDE's media applet, GNOME's media menu and the keyboard's
  play/pause/next/previous/stop keys drive it, and the widget shows the title,
  artist, album, cover art, position and length. If you have no session bus (a bare
  terminal, a headless box), the service simply does not start.
  WebKitGTK also plays audio through the host's GStreamer plugins. When the good plugin
  set (`gst-plugins-good` on Arch, `gstreamer1.0-plugins-good` on Debian or Ubuntu) is
  missing, starting a track locks up the window, so the Jukebox page opens a message box
  naming the package and install command, and keeps every Play control disabled until
  **Check again** sees the plugins. The Soundtrack tab shows the same requirement.
- **Windows and macOS** — the page uses the browser's Media Session API, which is
  what those systems read for the media overlay and the keyboard's media keys.

Artwork is handed over as an absolute URL (`http://127.0.0.1:<port>/api/music/cover/…`): the media
widget is a separate process and cannot resolve the page's own relative route, which is why it used
to show a title and no cover. The bridge answers media keys from the moment the player bar mounts,
so a key works before the first Play of the session, not only after one.

Seeking from the OS seeks the page, and commands from the OS go through
`/api/player/command`, so the two never disagree about what is playing.

## Managing a game's soundtrack

Every game with audio gets a **Soundtrack** tab: how many files, how much space, and
the list with title, album, year and duration. From there you can play all, shuffle,
star a track, or delete one.

### Uploading a rip

**Upload files** picks audio files; **Folder** picks a whole folder and keeps the
directory names, which is how a multi-disc rip says which disc each file is on.

Either way a review dialog comes up before anything is sent, with one row per file —
the file name, **disc**, **track** and **title** — plus album, artist and year for the
set.

<p align="center">
  <img src="images/readme-upload.png" alt="The upload dialog: disc, track and title for each file" width="100%">
  <br>
  <sub>The review dialog: what the file says, what the name suggests, and what will be written.</sub>
</p>

<p align="center">
  <img src="images/readme-soundtrack.png" alt="The soundtrack tab, with the upload and retag actions" width="100%">
</p>

What it does with what you typed:

- Tags are written into the audio **before** upload — ID3v2.4 for `.mp3`, Vorbis
  comments for `.flac`, including the embedded cover when the file has one. Other
  formats are uploaded untouched.
- Titles that are internal names (`Bgm_01`, `SONG7US`, `FILE1`) are replaced with the
  name from the file, and a title that already carries its own number keeps it.
- Files are numbered in track order. A two-disc set keeps its discs: `1-01 - Title.flac`,
  `2-01 - Title.flac`, with the disc written as `TPOS` / `DISCNUMBER`. RomM replaces a
  soundtrack file uploaded under an existing name, so a disc has to be in the name or
  disc two overwrites disc one.

### Fixing what is already there

**Fix tags** does the same work in place: it rebuilds each title from the file name,
numbers tracks per disc, rewrites the tags and re-uploads over the same files. No
re-upload, no duplicates. **Rescan game** asks RomM to re-read the folder if you added
files on the server side instead.

Uploading needs RomM's `roms.write` and `tasks.run` scopes; deleting needs
`roms.write`. A token paired without them still plays everything and says what is
missing.

## Console sound files

`.spc`, `.vgm`, `.vgz` and `.gym` play too. They carry no tags, so they show their
file name and have no duration until they start.
