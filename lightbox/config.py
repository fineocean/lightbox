"""Settings, stored as JSON in the user config folder (CONFIG in constants.py).
load_config() checks every value and replaces bad ones with defaults."""

import glob
import json
import math
import os
import sys
import threading

from .constants import (CACHE_DIR, CONFIG, DATE_FORMATS, DATE_LEVELS, DESCRIPTION_MAX, FEED_ZOOM_RANGE,
                        GRID_COLS_RANGE, LAYOUTS, LEGACY, LEGACY_CACHE_DIR, LEGACY_CONFIG,
                        MOSAIC_ROW_RANGE, MOSAIC_STYLES, SORTS,
                        TITLE_MAX)
from .keys import DEFAULTS as KEY_DEFAULTS, MAX_KEYS


def _str_or_none(v):
    return v if isinstance(v, str) else None


def _settings_file():
    """The settings file to read: ours, or on the first run after the rename
    from "Gallery", the old one (left untouched; saves go to ours). The old
    thumbnail cache moves over too."""
    if not LEGACY or os.path.exists(CONFIG) or not os.path.exists(LEGACY_CONFIG):
        return CONFIG
    if os.path.isdir(LEGACY_CACHE_DIR) and not os.path.exists(CACHE_DIR):
        try:
            os.rename(LEGACY_CACHE_DIR, CACHE_DIR)
        except OSError:
            pass                                  # a cache: it is rebuilt
    return LEGACY_CONFIG


def _set_aside():
    """A damaged settings file: keep it as config.json.bad, so the next save
    (with the defaults) doesn't destroy what can still be recovered from it."""
    try:
        os.replace(CONFIG, CONFIG + ".bad")
        print(f"lightbox: settings file damaged; kept as {CONFIG}.bad", file=sys.stderr)
    except OSError:
        pass


def load_config():
    # Temp files a crash mid-save left behind (older builds named them per thread).
    for name in glob.glob(glob.escape(CONFIG) + ".*tmp"):
        try:
            os.remove(name)
        except OSError:
            pass
    source = _settings_file()
    try:
        with open(source) as f:
            data = json.load(f)
    except OSError:                               # none yet (first run), or unreadable
        data = {}
    except (ValueError, RecursionError):          # RecursionError: absurdly nested
        data = None
    if not isinstance(data, dict):
        if source == CONFIG:                      # ours (the old Gallery file is never touched)
            _set_aside()
        data = {}
    # Main Menu > Keyboard Shortcuts: {action: [accelerator names]}, only for
    # changed keys, of actions that exist. keys.py checks the key names.
    keys = data.get("keys")
    data["keys"] = {k: [a for a in v if isinstance(a, str)][:MAX_KEYS] for k, v in keys.items()
                    if k in KEY_DEFAULTS and isinstance(v, list)} \
        if isinstance(keys, dict) else {}
    # Settings > Favorites: on or off, and the favorite photos (app only), oldest first.
    data["favorites_on"] = data.get("favorites_on") is True
    for key in ("roots", "pinned", "excluded", "favorites"):
        v = data.get(key)
        data[key] = [p for p in v if isinstance(p, str)] if isinstance(v, list) else []
    covers = data.get("covers")
    data["covers"] = {k: v for k, v in covers.items() if isinstance(k, str) and isinstance(v, str)} \
        if isinstance(covers, dict) else {}
    # Settings of removed features (photo groups, custom photo order).
    for key in ("orders", "groups", "recent_groups", "tags"):
        data.pop(key, None)
    folder_orders = data.get("folder_orders")
    data["folder_orders"] = {k: [p for p in v if isinstance(p, str)]
                             for k, v in folder_orders.items()
                             if isinstance(k, str) and isinstance(v, list)} \
        if isinstance(folder_orders, dict) else {}
    notes = data.get("descriptions")
    data["descriptions"] = {k: v[:DESCRIPTION_MAX] for k, v in notes.items()
                            if isinstance(k, str) and isinstance(v, str) and v.strip()} \
        if isinstance(notes, dict) else {}
    titles = data.get("titles")                   # folder names given in the app
    data["titles"] = {k: v[:TITLE_MAX] for k, v in titles.items()
                      if isinstance(k, str) and isinstance(v, str) and v.strip()} \
        if isinstance(titles, dict) else {}
    # Where you were per folder: {"photo": name, "mosaic"/"feed": [top photo name,
    # how far into it, the photo that was current then]} (see window/places.py).
    places, data["places"] = data.get("places"), {}
    for folder, p in (places.items() if isinstance(places, dict) else ()):
        if not (isinstance(folder, str) and isinstance(p, dict)):
            continue
        kept = {"photo": p["photo"]} if isinstance(p.get("photo"), str) else {}
        for view in ("mosaic", "feed"):
            s = p.get(view)
            if (isinstance(s, list) and len(s) == 3 and isinstance(s[0], str)
                    and isinstance(s[1], (int, float)) and not isinstance(s[1], bool)
                    and math.isfinite(s[1]) and isinstance(s[2], str)):
                kept[view] = s
        if kept:
            data["places"][folder] = kept
    sorts = data.get("sorts")                     # folder -> how it's sorted
    data["sorts"] = {k: v for k, v in sorts.items() if isinstance(k, str) and v in SORTS} \
        if isinstance(sorts, dict) else {}
    levels = data.get("date_levels")              # folder -> date sort's sections
    data["date_levels"] = {k: v for k, v in levels.items()
                           if isinstance(k, str) and v in DATE_LEVELS} \
        if isinstance(levels, dict) else {}
    views = data.get("folder_layouts")
    data["folder_layouts"] = {k: v for k, v in views.items() if isinstance(k, str) and v in LAYOUTS} \
        if isinstance(views, dict) else {}
    styles = data.get("mosaic_styles")            # folder -> "mosaic" / "grid"
    data["mosaic_styles"] = {k: v for k, v in styles.items()
                             if isinstance(k, str) and v in MOSAIC_STYLES} \
        if isinstance(styles, dict) else {}
    data["mosaic_style"] = data.get("mosaic_style") \
        if data.get("mosaic_style") in MOSAIC_STYLES else "mosaic"
    turns = data.get("turns")                     # photo -> degrees clockwise (app only)
    data["turns"] = {k: v for k, v in turns.items()
                     if isinstance(k, str) and v in (90, 180, 270)
                     and not isinstance(v, bool)} if isinstance(turns, dict) else {}
    # Photo size in the grid (columns) and mosaic (row height); None: the default.
    cols = data.get("grid_cols")
    data["grid_cols"] = cols if isinstance(cols, int) and not isinstance(cols, bool) \
        and GRID_COLS_RANGE[0] <= cols <= GRID_COLS_RANGE[1] else None
    px = data.get("mosaic_row_px")
    data["mosaic_row_px"] = float(px) if isinstance(px, (int, float)) and not isinstance(px, bool) \
        and MOSAIC_ROW_RANGE[0] <= px <= MOSAIC_ROW_RANGE[1] else None
    # Settings > Folder View: turned off; strips show only the folder's cover.
    data["folder_view_off"] = data.get("folder_view_off") is True
    data["strip_covers"] = data.get("strip_covers") is True
    # Settings > Sidebar: turned off (the sidebar button goes to the folder view).
    # Never together with the folder view off: then nothing could switch folders.
    data["sidebar_off"] = data.get("sidebar_off") is True and not data["folder_view_off"]
    data["folder_layout"] = "row" if data.get("folder_layout") == "row" else "strips"
    data["date_format"] = data.get("date_format") \
        if data.get("date_format") in DATE_FORMATS else DATE_FORMATS[0]
    for key in ("root", "cur", "photo"):          # where you were: strings or nothing
        data[key] = _str_or_none(data.get(key))
    data["sidebar"] = data.get("sidebar", True) is not False
    data["layout"] = data.get("layout") if data.get("layout") in LAYOUTS else "single"
    data["overview"] = data.get("overview") is True    # the folder view was showing
    z = data.get("feed_zoom")
    ok = isinstance(z, (int, float)) and not isinstance(z, bool) and math.isfinite(z)
    data["feed_zoom"] = min(max(float(z), FEED_ZOOM_RANGE[0]), FEED_ZOOM_RANGE[1]) if ok else 1.0
    return data


_save_failed = False
_save_lock = threading.Lock()


def save_config(data):
    """Write atomically, so a crash mid-write leaves the previous file intact.
    If the file can't be written (disk full, read-only folder), the app keeps
    the settings in memory and prints a note once."""
    with _save_lock:                       # one save at a time
        if not _frozen:
            _save(data)


_frozen = False


def freeze():
    """No more saves: the app data is about to be removed (Settings > Storage),
    and quitting would otherwise write the settings straight back."""
    global _frozen
    with _save_lock:                       # a save under way finishes first
        _frozen = True


def _save(data):
    global _save_failed
    folder = os.path.dirname(CONFIG)
    try:
        # Serialized before the file is opened: a dict changed meanwhile
        # (RuntimeError) skips this save and leaves the file as it was.
        text = json.dumps(data, indent=2)
    except (RuntimeError, TypeError, ValueError) as e:
        print(f"lightbox: couldn't save settings ({e})", file=sys.stderr)
        return
    tmp = f"{CONFIG}.{os.getpid()}.tmp"   # per process: two instances never share one
    try:
        os.makedirs(folder, exist_ok=True)
        with open(tmp, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, CONFIG)
        _save_failed = False
    except OSError as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        if not _save_failed:
            _save_failed = True
            print(f"lightbox: couldn't save settings ({e.strerror or e})", file=sys.stderr)
        return
    if os.name == "nt":                    # Windows can't open a folder to sync it
        return
    try:                                   # make the rename itself survive a crash
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass                               # the file is saved; this step is extra safety
