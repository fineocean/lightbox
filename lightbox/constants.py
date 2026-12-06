import os
import shutil
import sys
import warnings

from gi.repository import GdkPixbuf, GLib, Gtk

try:
    from . import _build      # written by meson: which build this is
except ImportError:           # run from the source folder: the full app
    _build = None

# PLAYBACK False is the build without a video player (meson -Dvideo_playback=false):
# videos get thumbnails (ffmpeg, sandboxed) and open in the system's video player.
# It is a separate app (own ID, name and settings), so both install side by side.
PLAYBACK = getattr(_build, "PLAYBACK", True)
APP_ID = getattr(_build, "APP_ID", "io.github.fineocean.Lightbox")
DATA_NAME = getattr(_build, "DATA_NAME", "lightbox")   # settings / cache folder name

# Shown in the About dialog; empty fields are left out.
APP_NAME = getattr(_build, "APP_NAME", "Lightbox")
VERSION = getattr(_build, "VERSION", "0.1.0")   # meson's project version when built
DEVELOPER = "FineOcean"
WEBSITE = "https://github.com/fineocean/lightbox"
ISSUES_URL = "https://github.com/fineocean/lightbox/issues"
COPYRIGHT = "© 2026 FineOcean"
LICENSE = Gtk.License.GPL_3_0  # GPL-3.0-or-later (see LICENSE)
# The About dialog's Details page (plain text) and What's New page (AppStream markup:
# <p>, <ul>, <li>). Keep the notes in step with the metainfo file's release.
ABOUT_TEXT = (
    "A fast, folder-based photo and video viewer. Point it at your folders and every "
    "folder of photos and videos beneath them is ready to browse, with no importing "
    "and no library to manage.\n\n"
    "Browse one photo at a time with a gliding film strip, as an uncropped mosaic, or "
    "as a full-width feed. Sort by name or by date, and pick up right where you "
    "left off.\n\n"
    "Private by design: no accounts, no ads, no tracking. Lightbox never connects to "
    "the internet, and it only ever reads your photos, never changes them."
)
RELEASE_NOTES = (
    "<p>First release.</p>"
    "<ul>"
    "<li>Single, mosaic and feed views, remembered per folder</li>"
    "<li>Sort by name, or by date in day, month or year sections</li>"
    "<li>Pin, rename, describe and reorder folders</li>"
    "<li>Videos and animated GIF and WebP</li>"
    "<li>Video thumbnails made in a separate sandbox</li>"
    "</ul>"
)

IN_FLATPAK = os.path.exists("/.flatpak-info")
WINDOWS = os.name == "nt"
CONFIG = os.path.join(GLib.get_user_config_dir(), DATA_NAME, "config.json")
# Windows: GLib's cache folder is the browser cache (INetCache), which Disk
# Cleanup empties; the cache goes in a subfolder of the settings folder instead.
CACHE_DIR = (os.path.join(os.path.dirname(CONFIG), "cache") if WINDOWS
             else os.path.join(GLib.get_user_cache_dir(), DATA_NAME))
CACHE = os.path.join(CACHE_DIR, "thumbs")
DIMS_FILE = os.path.join(CACHE_DIR, "dims.json")
DATES_FILE = os.path.join(CACHE_DIR, "dates.json")   # when photos were taken (EXIF)
HOME = os.path.expanduser("~")
# The app was called "Gallery" before: the full app carries its settings over
# once (the no-playback build starts fresh). Inside Flatpak the host's ~/.config
# is readable through the home permission. Linux only: Gallery never ran
# elsewhere, and a "gallery" folder there belongs to some other app.
LEGACY = DATA_NAME == "lightbox" and sys.platform.startswith("linux")
LEGACY_CONFIG = os.path.join(os.path.join(HOME, ".config") if IN_FLATPAK
                             else GLib.get_user_config_dir(), "gallery", "config.json")
LEGACY_CACHE_DIR = os.path.join(GLib.get_user_cache_dir(), "gallery")

THUMB_PX = 400        # short side of cached thumbnails
THUMB_LONG = 2000     # ...and their long side at most (long screenshots, panoramas),
THUMB_MIN = 168       # unless that would make the short side smaller than this
                      # (the 84px strip tile at 2x), which keeps tiles sharp
THUMB_MEMORY = 150 * 1024 * 1024    # thumbnails kept in memory (bytes)
FEED_MEMORY = 300 * 1024 * 1024     # sharp feed images kept in memory (bytes)
FULL_MEMORY = 256 * 1024 * 1024     # full-size single-view images kept in memory (bytes)
THUMB_DISK = 1024 * 1024 * 1024     # thumbnail cache on disk; oldest-used go first past this
SAVE_DELAY_MS = 1000  # "where you were" is saved at most this often while browsing
STRIP_PX = 84         # photo strip tile size
STRIP_PITCH = STRIP_PX + 6   # tile plus its row padding (3px each side)
STRIP_SNAP_MS = 200          # glide from photo to photo under the center frame
FULL_CAP = 4096       # longest side of images shown in the main view
MAX_DEPTH = 12        # how deep to look for photo folders under a root

MOSAIC_ROW_PX = 170   # target row height in the mosaic (the default size)
MOSAIC_ROW_RANGE = (90, 400)   # row heights resizing can reach
MOSAIC_SIZE_STEP = 1.2         # one resize step in the mosaic
GRID_COLS_RANGE = (2, 12)      # columns resizing can reach in the grid
MOSAIC_SCROLL_PX = 40          # touchpad Ctrl+scroll travel per size step
MOSAIC_GAP = 2        # gap between mosaic tiles
MOSAIC_PAD = 2        # mosaic side padding
MOSAIC_HEADER_PX = 46 # a date section's heading and line in the mosaic
SORTS = ("name", "date")   # how a folder can be sorted
DATE_LEVELS = ("day", "month", "year")   # date sort: the mosaic's sections, per folder
DATE_LEVEL = "month"                     # the default level
# How date headings are written (Settings): "Sat 2 March 2024", "Sat, March 2,
# 2024" or "2024-03-02". The first is the default.
DATE_FORMATS = ("day-first", "month-first", "iso")
LAYOUTS = ("single", "mosaic", "feed")
MOSAIC_STYLES = ("mosaic", "grid")  # the mosaic view: justified rows, or square tiles
GRID_PX = 170         # target tile size in the grid
MOSAIC_ICON = APP_ID + "-mosaic-symbolic"   # data/icons (installed under each build's ID)
HEART_ICON = APP_ID + "-heart-symbolic"             # a favorite
HEART_OUTLINE_ICON = APP_ID + "-heart-outline-symbolic"
# Settings > Favorites: hearted photos, shown per root as a folder of their
# own. This key is used wherever a folder path goes (sidebar, folder view,
# per-folder settings). It is never a real path.
FAVORITES = ":favorites"
SLICE_PX = 4096       # feed images are cut into slices at most this tall, so very
                      # long images stay sharp instead of being shrunk to a texture limit
FEED_MAX_PIXELS = 64_000_000   # a feed image decodes to at most this many pixels (256 MB)

ZOOM_MAX = 8.0           # photo view: up to 8x the fitted size
FEED_ZOOM_RANGE = (0.3, 3.0)
FOLDER_THUMB_PX = 64
TITLE_MAX = 40          # characters in a folder title given in the app
DESCRIPTION_MAX = 100   # characters in a folder description (two sidebar lines)

_COMMON = {"jpg", "jpeg", "png", "gif", "webp", "bmp", "tif", "tiff",
           "heic", "heif", "avif", "jxl", "svg"}
_SUPPORTED = {e for f in GdkPixbuf.Pixbuf.get_formats() for e in f.get_extensions()}
EXTS = {"." + e for e in _COMMON & _SUPPORTED}
VIDEO_EXTS = {".mp4", ".m4v", ".mov", ".mkv", ".webm", ".avi", ".3gp", ".mts", ".m2ts",
              ".wmv", ".ogv", ".mpg", ".mpeg"}
ANIM_EXTS = (".gif", ".webp")
# GdkPixbuf's animation API is deprecated; it is still the simplest way to play GIF/WebP.
warnings.filterwarnings("ignore", category=DeprecationWarning,
                        message=r"GdkPixbuf\.PixbufAnimation")

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
BWRAP = shutil.which("bwrap")     # bubblewrap: sandbox for ffmpeg / ffprobe
FLATPAK_SPAWN = shutil.which("flatpak-spawn")   # the same, inside the Flatpak
