# Big Picture themes

A theme changes how Big Picture looks: its colors, fonts, pictures, layout, and the name, year and
color of each platform. RomMArcade comes with one, and your own are folders next to your settings.

## Add a theme

1. Open Settings, Kiosk. The **Big Picture theme** card names the folder your themes go in. It is
   `themes` inside the data folder that `rommarcade where` prints.
2. Put the theme's folder there, so that you have `themes/night/theme.json`. The folder's name can hold
   letters, digits, `-` and `_`.
3. Press **Look again**, then pick the theme. Big Picture wears it the next time it opens.

A theme with a mistake in `theme.json` is listed with the reason and can't be picked. If a picked theme
is broken or removed later, Big Picture goes back to its own look and says so.

On Android the folder is private to the app, so only the built-in theme is practical there.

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
  "css": "theme.css"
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
| `css` | A style sheet, loaded last. |

A setting that is missing or wrong keeps the built-in value.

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

These classes stay the same between releases where possible:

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
| `.kiosk-head`, `.kiosk-hint` | The top bar and the legend |

A style sheet can load pictures and fonts from the internet, so look inside a theme before you use one
from somebody you don't know. It can't run code.
