<div align="center">

<img src="data/icons/hicolor/scalable/apps/io.github.fineocean.Lightbox.svg" width="128" alt="Lightbox icon">

# Lightbox

**A fast, elegant, folder-based photo and video viewer for Windows and Linux.**

[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE) ![GTK 4](https://img.shields.io/badge/GTK-4-4a86cf) ![libadwaita](https://img.shields.io/badge/libadwaita-1.7%2B-4a86cf) ![Python](https://img.shields.io/badge/python-3.10%2B-3776ab)

<img src="data/screenshots/readme/mosaic.webp" alt="The mosaic view" width="860">

</div>

## Features

- **Folder-based:** Lightbox works similar to a file manager. It only shows your photos and videos in their directory. It has no library or storage of its own.
- **Three views:** Single, Mosaic/Grid, and Feed view of photos.
- **Folder view:** See folders and its contents in one screen.
- **Sorting:** By name, day, month, or year. Date sorting groups photos in Mosaic/Grid view.
- **Organized sidebar:** Organize your folders easily.
- **Favorites:** See your favorite photos in one place.
- **Rotate:** Turn a photo in the app without changing the file.
- **Custom shortcuts:** Add your own shortcuts.
- **Picks up where you left off:** Scroll positions in all views are saved.
- **Fullscreen without losing the interface:** Headers and strips are accessible even in fullscreen.
- **Privacy:** No accounts, ads, tracking, or telemetry. Lightbox does not connect to the internet.
- **Safe by design:** Lightbox by default only reads your photos. It does not change or edit the files.

## Screenshots

<table>
  <tr>
    <td width="50%"><img src="data/screenshots/readme/single.webp" alt="Single view with the film strip"></td>
    <td width="50%"><img src="data/screenshots/readme/feed.webp" alt="The feed view"></td>
  </tr>
  <tr>
    <td width="50%"><img src="data/screenshots/readme/video.webp" alt="A video playing in the single view"></td>
    <td width="50%"><img src="data/screenshots/readme/mosaic-wide.webp" alt="The mosaic with the sidebar hidden"></td>
  </tr>
  <tr>
    <td width="50%"><img src="data/screenshots/readme/grid.webp" alt="The grid view"></td>
    <td width="50%"><img src="data/screenshots/readme/favorites.webp" alt="Favorites"></td>
  </tr>
  <tr>
    <td width="50%"><img src="data/screenshots/readme/settings.webp" alt="Settings"></td>
    <td width="50%"><img src="data/screenshots/readme/shortcuts.webp" alt="Keyboard shortcuts"></td>
  </tr>
</table>

<p align="center">
  <img src="data/screenshots/readme/fullscreen.webp" alt="Fullscreen with the film strip shown" width="860">
</p>

<p align="center">
  <img src="data/screenshots/readme/folders.webp" alt="The folder view: every folder as a strip of its photos" width="860">
</p>

<p align="center">
  <img src="data/screenshots/readme/folders-row.webp" alt="The folder view in the Single Row layout, with folder covers" width="860">
</p>

## Install

### Flatpak

A Flathub release is planned. Until then you can build the Flatpak yourself with [flatpak-builder](https://docs.flatpak.org/en/latest/flatpak-builder.html):

```sh
flatpak install flathub org.flatpak.Builder org.gnome.Sdk//51
flatpak run org.flatpak.Builder --user --install --force-clean build-dir io.github.fineocean.Lightbox.yml
flatpak run io.github.fineocean.Lightbox
```

### From source

Requirements:

- Python 3.10 or newer with PyGObject
- GTK 4 and libadwaita 1.7 or newer
- GStreamer with the usual plugins, for video playback
- Optional: `ffmpeg` / `ffprobe` for video thumbnails, and `bwrap` (bubblewrap) to run them sandboxed

On Fedora Workstation everything except ffmpeg is already installed (`sudo dnf install ffmpeg-free`).

Run it straight from a checkout:

```sh
git clone https://github.com/fineocean/lightbox.git
cd lightbox
python3 -m lightbox
```

Or install it system-wide with [Meson](https://mesonbuild.com):

```sh
meson setup _build
meson install -C _build
```

### Without the video player

Lightbox can also be built without its video player. Videos still show in your folders with thumbnails (made by ffmpeg in a separate sandbox), but the app never decodes them itself: opening one shows a still frame, and its play button hands the video to your system's video player. This leaves GStreamer's decoders out of the app entirely.

It's a separate app, **Lightbox (No Playback)** (`io.github.fineocean.Lightbox.NoPlayback`, command `lightbox-noplayback`), with its own settings, so it installs beside the full one:

```sh
flatpak run org.flatpak.Builder --user --install --force-clean build-dir io.github.fineocean.Lightbox.NoPlayback.yml
# or with Meson:
meson setup _build -Dvideo_playback=false
meson install -C _build
```

### Windows

Download `Lightbox-Setup-<version>.exe` from [Releases](https://github.com/fineocean/lightbox/releases) and run it. The Windows version is the build without the video player: videos show with thumbnails and open in your default video player.

The installer is built by the **Windows** workflow in GitHub Actions (`.github/workflows/windows.yml`). It runs on version tags (`v*`), where it attaches the installer to the release, and by hand from the Actions tab. The build files are in `windows/`.

## Keyboard shortcuts

| Key | Action |
|---|---|
| <kbd>1</kbd> <kbd>2</kbd> <kbd>3</kbd> | Single view, mosaic, feed (<kbd>2</kbd> again: switch between the mosaic and the grid) |
| <kbd>S</kbd>, <kbd>F9</kbd> | Next screen: photos alone → with the sidebar → folder view |
| <kbd>F</kbd>, <kbd>F11</kbd>, double-click | Fullscreen |
| <kbd>←</kbd> <kbd>→</kbd>, <kbd>Page Up</kbd> <kbd>Page Down</kbd> | Previous / next photo (single view) |
| <kbd>Home</kbd> <kbd>End</kbd> | First / last photo (single view) |
| <kbd>+</kbd> <kbd>−</kbd> <kbd>0</kbd> | Zoom in / out / fit; in the mosaic and grid, bigger / smaller / default photos. Also <kbd>Ctrl</kbd>+scroll or pinch |
| <kbd>R</kbd>, <kbd>Shift</kbd>+<kbd>R</kbd> | Rotate right / left (single view) |
| <kbd>L</kbd> | Favorite or unfavorite (single view) |
| <kbd>F5</kbd>, <kbd>Ctrl</kbd>+<kbd>R</kbd> | Rescan folders and reload edited photos |
| <kbd>Ctrl</kbd>+<kbd>O</kbd> | Add a folder |
| <kbd>Ctrl</kbd>+<kbd>,</kbd> | Settings |
| <kbd>Ctrl</kbd>+<kbd>?</kbd> | Keyboard Shortcuts |
| <kbd>Esc</kbd> | Leave fullscreen, otherwise next screen as <kbd>S</kbd> (fixed) |
| <kbd>Space</kbd> | Play or pause a video, otherwise next photo (fixed). Without the video player: open the video in your video player |

## Supported formats

- **Photos:** JPEG, PNG, GIF, WebP, BMP, TIFF and SVG, plus HEIC, AVIF and JPEG XL when your system can decode them
- **Videos:** MP4, MOV, M4V, MKV, WebM, AVI, 3GP, MTS, WMV, OGV and MPEG

## App Data

Lightbox never writes to your photo folders (Flatpak can only read them). App data is stored in two folders:

| Path (Linux) | Contents |
|---|---|
| `~/.config/lightbox/config.json` | Folders, pins, names, descriptions, covers, sorts, views, rotations, favorites, shortcuts, settings and where you were |
| `~/.cache/lightbox/thumbs/` | Thumbnails, trimmed to 1 GB (least recently used first) |
| `~/.cache/lightbox/dims.json` | Photo sizes, so views lay out instantly |
| `~/.cache/lightbox/dates.json` | When photos were taken, for sorting by date |

In the Flatpak these folders are under `~/.var/app/io.github.fineocean.Lightbox/`. On Windows the settings folder is `%LOCALAPPDATA%\lightbox`, and the cache folder is `%LOCALAPPDATA%\lightbox\cache`.

The cache folder is safe to delete. Damaged `config.json` is kept as `config.json.bad` and Lightbox starts with defaults.

## Security

- Photos are decoded by GdkPixbuf. Where it uses the glycin loaders (as on recent Fedora and in the GNOME runtime), each image is decoded in its own sandboxed process.
- Video thumbnails, sizes and durations come from `ffmpeg` / `ffprobe` running in a sandbox of their own: bubblewrap when run from source, the Flatpak portal's sandbox in the Flatpak. They can read only the one video, with no home folder and no network. If no sandbox is available they run without one and Lightbox prints a note. On Windows they always run without one.
- Video playback uses GStreamer, as GNOME's own video player does.
- Lightbox makes no network connections and writes its settings atomically, so a crash never leaves them half-written.

## Contributing

Bug reports and suggestions are welcome in the [issue tracker](https://github.com/fineocean/lightbox/issues). Please include your distribution, GTK and libadwaita versions, and steps to reproduce.

<details>
<summary><b>Project layout</b></summary>

```
lightbox/               the application (a Python package; run with python3 -m lightbox)
  app.py                the application
  constants.py          sizes, paths, supported formats, About details
  config.py             loading, checking and saving settings
  keys.py               shortcut actions, default keys, key matching
  media.py              finding, measuring and decoding photos and videos; the sandbox
  layout.py             row math for the mosaic and the grid
  util.py, logs.py      small helpers
  style.css             all styling
  widgets/              strip tile, mosaic row, feed item, zoom view, sidebar rows,
                        folder view strip
  window/               the main window, one module per area:
    main.py               building the window
    chrome.py             fullscreen and keyboard shortcuts
    folders.py            roots, folder list, pin / exclude / cover
    folder_order.py       rearranging folders
    views.py              opening folders and switching views
    overview.py           the folder view and the widening sidebar
    photo.py              single view: strip, video, animations, rotation
    mosaic.py             photo shapes, justified rows and grid, photo size
    sorting.py            sorting by name or date, the mosaic's date sections
    favorites.py          favorites and the heart
    menus.py              right-click menus
    dialogs.py            Settings, Keyboard Shortcuts and About
    feed.py               the feed, its zoom and sharp image loading
    places.py             remembering where you were
    thumbs.py             thumbnail loading
data/                   desktop entry, AppStream metadata, icons, screenshots
bin/lightbox.in         the installed launcher
windows/                Windows build: launcher, PyInstaller spec, build script, installer script
.github/workflows/      the Windows installer build
meson.build             build and install
io.github.fineocean.Lightbox.yml   Flatpak manifest
```

</details>

<details>
<summary><b>Architecture</b></summary>

- **One window object.** `LightboxWindow` is built from the mixins in `window/`. They share state as attributes of the window, so an attribute set in one module is read in others.
- **Threads.** Scanning, decoding, measuring and date reading run on worker threads. Workers never touch widgets: they hand results to the main thread with `GLib.idle_add`.
- **Stale results.** Four counters mark when background work is out of date: `scan_gen` (folder scan), `mosaic_gen` (measuring), `date_gen` (dates) and `decode_gen` (thumbnails and images; bumped by a refresh). Work records its counter when it starts, and its result is dropped if the counter has changed. After the window closes, `finished` is true and all results are dropped.
- **Favorites.** `FAVORITES` (`":favorites"`) is a folder path that is never a real path. It works everywhere a folder path does: view, sort, place and cover settings. `folder_media()` lists the photos of any folder, Favorites included.
- **Settings.** `config.load_config()` checks every value and replaces bad ones with defaults. The rest of the code trusts `self.config`. Each change is saved with `save_config()`.
- **Photo files are never changed.** Rotations, titles, descriptions, covers and favorites live in `config.json` only.

</details>

## License

Lightbox is free software, released under the [GNU General Public License v3.0 or later](LICENSE).

The photos and videos in the screenshots are public domain or CC0, from Wikimedia Commons; see [data/screenshots/CREDITS.txt](data/screenshots/CREDITS.txt).
