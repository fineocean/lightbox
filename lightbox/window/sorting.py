"""Sorting. A folder sorts by name, or by date in sections of a day, month or
year (when the photo was taken, else the file's modified time). The sort is
kept per folder and applies to every view."""

import datetime
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor

from gi.repository import Gio, GLib, Gtk

from ..config import save_config
from ..constants import DATE_FORMATS, DATE_LEVEL, DATE_LEVELS, DATES_FILE, SORTS
from ..media import is_video, photo_taken

# The sort menu's rows: name, or a date level (by date, in sections of that size).
SORT_ROWS = (("name", "Name"), ("day", "Day"), ("month", "Month"), ("year", "Year"))
DEFAULT_SORT = "name"
UNKNOWN_TIME = float("inf")    # unreadable date: sorts last, under "Unknown Date"


def date_label(seconds, level, fmt=DATE_FORMATS[0]):
    """A date section's heading. Day-first: "Sat 2 March 2024", "March 2024",
    "2024"; month-first: "Sat, March 2, 2024", "March 2024", "2024"; iso:
    "2024-03-02", "2024-03", "2024"."""
    try:
        d = datetime.datetime.fromtimestamp(seconds)
    except (OverflowError, OSError, ValueError):
        return "Unknown Date"
    if level == "year":
        return str(d.year)
    if fmt == "iso":
        return f"{d:%Y-%m}" if level == "month" else f"{d:%Y-%m-%d}"
    if level == "month":
        return f"{d:%B} {d.year}"
    if fmt == "month-first":
        return f"{d:%a}, {d:%B} {d.day}, {d.year}"
    return f"{d:%a} {d.day} {d:%B} {d.year}"


def read_time(path, entry):
    """(Worker.) (seconds, new cache entry or None): when the photo was taken
    (JPEG EXIF), else when the file was last modified. `entry` is the cached
    [mtime_ns, taken], reused while the file is unchanged."""
    try:
        mtime = os.stat(path).st_mtime_ns
    except OSError:                    # gone meanwhile, or unreadable
        return UNKNOWN_TIME, None
    new = None
    if not entry or entry[0] != mtime:
        entry = new = [mtime, None if is_video(path) else photo_taken(path)]
    return (entry[1] if entry[1] is not None else mtime / 1e9), new


def write_taken(taken):
    """(Worker.) Save the dates cache. Best effort, like the shapes cache."""
    try:
        os.makedirs(os.path.dirname(DATES_FILE), exist_ok=True)
        tmp = DATES_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(taken, f)
        os.replace(tmp, DATES_FILE)
    except OSError:
        pass


class SortingMixin:
    def setup_sorting(self):
        self.taken = self.load_taken()   # path -> [mtime_ns, when taken or None] (dates.json)
        # Per folder: {path: seconds} for its date sort. Reading the dates takes
        # a stat and an EXIF read per file, so it runs on a worker (read_dates);
        # until then the cached dates stand in.
        self.date_times = {}
        self.date_reading = {}           # folder -> date_gen of the read under way
        self.date_gen = 0                # a refresh bumps it: earlier reads are stale
        self.date_stop = threading.Event()   # set at quit: reads stop
        self.date_pool = ThreadPoolExecutor(max_workers=1)

    def sort_button(self):
        """The header's sort button: under a "Sort by…" heading, the radio rows
        Name / Day / Month / Year."""
        self.sort_action = Gio.SimpleAction.new_stateful(
            "sort", GLib.VariantType.new("s"), GLib.Variant("s", DEFAULT_SORT))
        self.sort_action.connect("change-state", lambda _a, v: self.pick_sort(v.unpack()))
        self.add_action(self.sort_action)
        menu = Gio.Menu()
        menu.append_section("Sort by…", self.sort_menu())
        self.show_sort(None)
        return Gtk.MenuButton(icon_name="view-sort-ascending-symbolic", tooltip_text="Sort",
                              menu_model=menu, css_classes=["flat"])

    def sort_menu(self):
        """The sort rows (radio items on win.sort), for the sort button and the
        photo right-click menu's Sort By submenu."""
        rows = Gio.Menu()
        for key, label in SORT_ROWS:
            rows.append(label, f"win.sort::{key}")
        return rows

    def pick_sort(self, key):
        if key in DATE_LEVELS:
            self.set_date_level(key)
        else:
            self.set_sort(key)

    def sort_of(self, folder):
        return self.config["sorts"].get(folder, DEFAULT_SORT)

    def date_level_of(self, folder):
        return self.config["date_levels"].get(folder, DATE_LEVEL)

    def show_sort(self, folder):
        """Mark the folder's sort in the menu (for date, its level's row)."""
        sort = self.sort_of(folder)
        key = self.date_level_of(folder) if sort == "date" else sort
        self.sort_action.set_state(GLib.Variant("s", key))

    def sorted_media(self, folder):
        """The folder's photos in its sort order. By date before the dates are
        read: the cached dates if every photo has one, else name order. The
        read runs in the background; dates_read re-sorts when it is done."""
        media = self.folder_media(folder)            # name order (favorites: newest first)
        if self.sort_of(folder) != "date":
            return media
        times = self.date_times.get(folder)
        if times is None or any(p not in times for p in media):
            self.read_dates(folder, media)
            times = {p: self.cached_time(p) for p in media}
            if None in times.values():
                self.date_times.pop(folder, None)    # no sections until read
                return media
            self.date_times[folder] = times
        return sorted(media, key=times.get)          # stable: equal times keep name order

    def set_sort(self, mode, changed=False):
        """Sort the current folder by `mode`. Re-sorts only if something changed
        (`changed`: the date level did), so picking the sort in use doesn't
        rebuild the views."""
        if mode not in SORTS or not self.cur:
            return
        if self.sort_of(self.cur) != mode:
            if mode == DEFAULT_SORT:
                self.config["sorts"].pop(self.cur, None)     # the default
            else:
                self.config["sorts"][self.cur] = mode
            save_config(self.config)
            changed = True
        self.show_sort(self.cur)
        if changed:
            self.apply_order(self.sorted_media(self.cur))

    def set_date_level(self, level):
        """Day / Month / Year: sort by date, in sections of that size."""
        if level not in DATE_LEVELS or not self.cur:
            return
        changed = self.date_level_of(self.cur) != level
        if changed:
            if level == DATE_LEVEL:
                self.config["date_levels"].pop(self.cur, None)   # the default
            else:
                self.config["date_levels"][self.cur] = level
            save_config(self.config)
        self.set_sort("date", changed)

    def apply_order(self, images):
        """Show the current folder in a new order in every view, keeping the
        current photo and the mosaic's scroll height."""
        if not images:
            if self.images:              # emptied on disk since it opened: show that
                self.show_folder(self.cur)
            return                       # else already empty: nothing to reorder
        current = self.current
        self.images = images
        self.image_pos = {p: i for i, p in enumerate(images)}
        self.strip_aim = None              # it pointed into the old order
        self.store.splice(0, self.store.get_n_items(),
                          [Gtk.StringObject.new(p) for p in ["", *images, ""]])
        if current in self.image_pos:
            self.index = self.image_pos[current]
        else:                              # the current photo is gone from disk
            self.index = -1
            self.select_index(0, center=False)   # shows the new current photo
        self.center_strip(self.index, animate=False)
        self.update_arrows()
        if self.layout == "mosaic":
            adj = self.mosaic_scroll.get_vadjustment()
            keep = adj.get_value()
            self.layout_mosaic()
            GLib.idle_add(adj.set_value, keep)        # returns None: runs once
        elif self.layout == "feed":
            self.layout_feed()

    # ----- dates: when taken (JPEG EXIF), else the file's modified time -----

    def load_taken(self):
        """The dates cache (dates.json), well-formed entries only."""
        try:
            with open(DATES_FILE) as f:
                data = json.load(f)
        except (OSError, ValueError, RecursionError):   # RecursionError: absurdly nested
            return {}
        if not isinstance(data, dict):
            return {}
        num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
        return {p: e for p, e in data.items()
                if isinstance(p, str) and isinstance(e, list) and len(e) == 2
                and isinstance(e[0], int) and (e[1] is None or num(e[1]))}

    def save_taken(self):
        """Save a copy of the dates cache on the worker. Skipped once quitting."""
        if not self.date_stop.is_set():
            self.date_pool.submit(write_taken, dict(self.taken))

    def forget_taken(self, paths):
        """Housekeeping (main.py): drop the dates of files that are gone."""
        gone = [p for p in paths if p in self.taken and not os.path.exists(p)]
        for p in gone:
            del self.taken[p]
        if gone:
            self.save_taken()
        return False

    def cached_time(self, path):
        """The photo's time from the cache (as read_time gives it), or None."""
        entry = self.taken.get(path)
        if not entry:
            return None
        return entry[1] if entry[1] is not None else entry[0] / 1e9

    def read_dates(self, folder, media):
        """Read every photo's date on the worker, then re-sort (dates_read)."""
        gen = self.date_gen
        if self.date_stop.is_set() or self.date_reading.get(folder) == gen:
            return                       # quitting, or a current read is under way
        self.date_reading[folder] = gen
        known = {p: self.taken.get(p) for p in media}
        stop = self.date_stop

        def work():
            times, fresh = {}, {}
            for p in media:
                if stop.is_set():        # quitting: stop, so exit doesn't wait
                    return
                times[p], entry = read_time(p, known.get(p))
                if entry is not None:
                    fresh[p] = entry
            GLib.idle_add(self.dates_read, folder, gen, times, fresh)
        self.date_pool.submit(work)

    def refresh_dates(self):
        """Refresh: read every folder's dates again, since edited photos can have new
        ones. Reads under way become stale."""
        self.date_gen += 1
        self.date_times.clear()

    def stop_dates(self):
        """Quitting: queued and running reads stop; a dates.json write still
        finishes."""
        self.date_stop.set()
        self.date_pool.shutdown(wait=False)

    def dates_read(self, folder, gen, times, fresh):
        """A folder's dates are in: cache them, and re-sort if they changed."""
        if self.finished:
            return False
        if self.date_reading.get(folder) == gen:
            del self.date_reading[folder]
        if fresh:                        # keyed by mtime, so valid even from a stale read
            self.taken.update(fresh)
            self.save_taken()
        if gen != self.date_gen:         # started before a refresh: read again
            if folder == self.cur and self.sort_of(folder) == "date":
                self.read_dates(folder, self.folder_media(folder))
            return False
        before = self.date_times.get(folder)
        self.date_times[folder] = times
        if times != before and folder == self.cur and self.sort_of(folder) == "date":
            self.resort_keeping_place()
        return False

    def resort_keeping_place(self):
        """Re-sort the current folder (its dates came in), keeping the same
        photos at the top of the mosaic rather than the same scroll height."""
        pending = self.mosaic_restore
        spot = None if pending or self.layout != "mosaic" else self.mosaic_spot()
        # The feed likewise keeps the photo at its top (or the one being restored).
        feed = None
        if self.layout == "feed":
            feed = (self.feed_focus, self.feed_focus_into) if self.feed_focus else self.feed_spot()
        self.apply_order(self.sorted_media(self.cur))
        if feed and feed[0]:
            path = feed[0] if feed[0] in self.image_pos else self.path_in(feed[0])
            if path:
                self.feed_focus, self.feed_focus_into = path, feed[1]
                self.feed_focus_tries = 0
                self.wake_feed()
        if pending:
            self.mosaic_restore = (pending[0], pending[1], 0)
        elif spot and spot[0]:
            path = self.path_in(spot[0])
            if path:
                self.mosaic_restore = (path, spot[1], 0)
        if self.mosaic_restore is not None:
            self.wake_mosaic()

    def date_sections(self):
        """[(heading, [photos])] by day / month / year when the folder sorts by
        date and its dates are known; else []."""
        times = self.date_times.get(self.cur)
        if self.sort_of(self.cur) != "date" or not times \
                or any(p not in times for p in self.images):
            return []
        level = self.date_level_of(self.cur)
        fmt = self.config["date_format"]
        sections = []
        for path in self.images:                     # already in date order
            label = date_label(times[path], level, fmt)
            if not sections or sections[-1][0] != label:
                sections.append((label, []))
            sections[-1][1].append(path)
        return sections
