# Themes

A theme changes how RomMArcade looks. The same theme works in the app and in Big Picture, and each has its
own choice. In the app it sets the colors and the font. In Big Picture it also sets the pictures, the layout,
and the name, year and color of each platform. RomMArcade comes with one look, the theme store has more, and
your own are folders next to your settings.

In Kiosk mode, getting, removing or picking a theme needs the PIN, like every other change.

## Pick one for the app

Open Settings, Appearance. **Theme** has the themes on this machine, and **Theme store** the ones you can get.
**Get and use** downloads a theme and puts it on. **Update** gets a newer version, and **Remove** takes away a
theme that came from the store. The choice is this device's own: a phone and the machine it is linked to can
differ.

## Pick one in Big Picture

Hold A (or Enter, or the right mouse button) on a platform and choose **Themes**. **Yours** has the themes on
this machine and **Store** the ones you can get. Pressing a theme puts it on at once, after getting it if it
isn't here yet. A theme with a newer version in the store says **Update** there. Right goes to **Remove**,
for a theme that came from the store.

A cabinet locked with a PIN has no Themes in its menu.

## Add a theme

1. Open Settings, Appearance. The **Theme** card names the folder your themes go in. It is
   `themes` inside the data folder that `rommarcade where` prints.
2. Put the theme's folder there, so that you have `themes/night/theme.json`. The folder's name can hold
   letters, digits, `-` and `_`.
3. Press **Look again**, then **Use**. For Big Picture, pick it in Settings, Kiosk, and it is on the next time
   Big Picture opens.

A theme with a mistake in `theme.json` is listed with the reason and can't be picked. If a picked theme
is broken or removed later, the app and Big Picture go back to their own look and say so.

On Android the folder is private to the app, so use the store there.

## Make one

`theme.json` lies over the built-in theme, so it only says what it changes. This is a whole theme:

```json
{
  "name": "Night",
  "colors": { "background": "#101018", "accent": "#ffb000" }
}
```

And this is everything there is:

```json
{
  "name": "Night",
  "author": "Your name",
  "colors": {
    "background": "#0b1220",
    "panel": "#0f1829",
    "text": "#f4f8fc",
    "muted": "#a9b4c4",
    "accent": "#34f2e8",
    "accent2": "#ff4fd8",
    "line": "rgba(244, 248, 252, .10)"
  },
  "fonts": { "title": "fonts/title.woff2", "text": "fonts/text.woff2" },
  "images": {
    "logo": "art/logo.svg",
    "background": "art/background.webp",
    "platform": "art/consoles/{platform}.png",
    "platformLogo": "art/logos/{platform}.svg",
    "platformBackground": "art/backgrounds/{platform}.webp"
  },
  "layout": { "listSide": "left", "neighbors": true, "timeline": true, "covers": true },
  "video": { "delay": 1.5, "fit": "contain" },
  "platforms": {
    "snes": { "name": "Super Nintendo", "released": "1990-11", "color": "#5a4fcf" }
  },
  "css": "theme.css",
  "app": {
    "scheme": "dark",
    "colors": { "accent": "#ffb000", "good": "#55f2a4", "warning": "#f5b83d", "bad": "#ff7a7a" },
    "css": "app.css"
  }
}
```

| Setting | What it does |
|---|---|
| `colors` | Any CSS color. `accent` is the highlight, `muted` the quiet text, `line` the borders. |
| `fonts` | Font files in the theme's folder: `title` for platform and game names, `text` for the rest. |
| `images.logo` | In place of the RomMArcade name, top left. |
| `images.background` | Behind everything. |
| `images.platform` | In place of the drawing of the console. |
| `images.platformLogo` | In place of the platform's name in large letters. |
| `images.platformBackground` | Behind everything on the platform screen, and behind the list on the game screen. |
| `layout.listSide` | `left` or `right`: the side the list of games is on. |
| `layout.neighbors` | The platforms before and after, at the sides. |
| `layout.timeline` | The row of years. |
| `layout.covers` | The row of covers under a platform's name. |
| `video.delay` | Seconds on a game before its video plays, from 0.5 to 30. |
| `video.fit` | `contain` shows the whole video, `cover` crops it to fill the banner. |
| `platforms` | A platform's own name, color, and release date. The date (`1990`, `1990-11` or `1990-11-21`) moves the platform in the order. |
| `css` | A style sheet for Big Picture, loaded last. |
| `app.colors` | Colors for the app alone, over the ones in `colors`. It also takes `good`, `warning` and `bad`. |
| `app.scheme` | `dark` or `light`. Without it, the app goes by how light the background is, if that is a hex or `rgb()` color. |
| `app.css` | A style sheet for the app, loaded last. |

A setting that is missing or wrong keeps the built-in value. The app uses `colors`, `fonts.text` and `app`, and
works out its other shades from those. Everything else is Big Picture's.

### Names of platforms

`{platform}` in a picture's path, and the names under `platforms`, can be any name the platform goes by:
its folder name in RomM, RomM's slug, or the id its emulator has here, such as `snes`, `psx` or `gc`.
Recently played is `recent` and All games is `all`. A picture called `default` is used for every platform
without its own.

### Files

A theme can hold `svg`, `png`, `jpg`, `webp`, `avif` and `gif` pictures, `woff2`, `woff`, `ttf` and `otf`
fonts, and `css`. Each can be up to 32 MB. Paths start at the theme's folder, and nothing outside it is
served.

### Style sheet

These Big Picture classes stay the same between releases where possible:

| Class | What it is |
|---|---|
| `.bp-stage` | The platform screen |
| `.bp-console` | A console, with `.bp-side` for the arrows |
| `.bp-caption`, `.bp-covers`, `.bp-years` | The name, the covers and the years |
| `.bp-games` | The game screen |
| `.bp-games-art` | The platform's picture, behind the list |
| `.bp-banner` | The highlighted game's banner |
| `.bp-video` | The game's video, over the banner. `.bp-banner.playing` while it plays |
| `.bp-tabs`, `.bp-tab` | Installed and Not installed |
| `.bp-list`, `.bp-game`, `.bp-game.on` | The list, a game, and the highlighted game |
| `.bp-info`, `.bp-facts`, `.bp-info-summary` | What is told about that game |
| `.bp-menu`, `.bp-menu-item` | The menu a held A opens |
| `.bp-pad` | The controller layout |
| `.bp-scores` | A game's high scores |
| `.bp-saver`, `.bp-saver-name` | The screensaver, and the name of the game it shows |
| `.kiosk-head`, `.kiosk-hint` | The top bar and the legend |

A style sheet of your own can load pictures and fonts from the internet, so look inside a theme before you use one
from somebody you don't know. It can't run code.

## The theme store

The store is the [`themes`](../themes) folder of this repository. RomMArcade reads `themes/index.json` from the
main branch when you open the store, so a theme that is merged there is in the store a few minutes later,
without a new release.

To add a theme or change one:

1. Put its folder in `themes/`, named with lower case letters, digits and `-`.
2. Give its `theme.json` a `name`, an `author`, a one-line `description` and a `preview`: the path of a 16:9
   picture of the platform screen in the folder, about 960 by 540.
3. Run `python3 tools/theme_index.py`, which writes the list, and open a pull request with both.

Every file needs a license that lets it be shared here. A theme in the store can't load anything from outside its
folder, and `theme_index.py` refuses one that does.

RomMArcade takes only the files on the list, checks each against its checksum, and puts a theme in place whole or
not at all. It marks the folders it makes with `.store.json` and never changes or removes one without it. An
update replaces the whole folder, so copy a store theme to a new folder before you change it.

To try a theme before it is merged, serve the folder with `python3 -m http.server` in `themes/` and start
RomMArcade with `ROMMARCADE_THEME_STORE=http://127.0.0.1:8000`.
