"""Where you were in each folder, in each view, kept across restarts:

  single  the photo you were on
  mosaic  the row at the top of the view (by its first photo) and how far into it
  feed    the photo at the top of the view and how far into it (a fraction)

Mosaic and feed places also note the photo that was current when saved. If
the current photo has changed since (opened one and browsed on), the view
shows the new current photo instead."""

from gi.repository import GLib, Gtk

from ..constants import FAVORITES
from ..util import basename

REMEMBER_MS = 250     # scrolling: note the place at most this often
SETTLE_FRAMES = 10    # frames before a restore accepts "can't scroll closer"


class PlacesMixin:
    def setup_places(self):
        self.place_note_id = 0
        self.mosaic_restore = None      # (photo, px into its row, tries) being brought back
        self.feed_focus_into = 0.0      # fraction of feed_focus's photo above the view's top
        self.mosaic_scroll.get_vadjustment().connect("value-changed",
                                                      lambda _a: self.note_place_soon())

    def places_of(self, folder):
        return self.config["places"].setdefault(folder, {})

    def place_key(self, path):
        """How a place names a photo of the current folder: its file name, or in
        Favorites its full path (its photos come from many folders, and two can
        share a name)."""
        return path if self.cur == FAVORITES else basename(path)

    def path_in(self, name):
        """A photo of the current folder by its place_key, or None."""
        return next((p for p in self.images if self.place_key(p) == name), None) if name else None

    # ----- noting -----

    def note_place_soon(self):
        if not self.place_note_id:
            self.place_note_id = GLib.timeout_add(REMEMBER_MS, self.note_place)

    def note_place(self):
        """Note the mosaic / feed scroll position. The single view's photo is
        noted as it changes (save_place)."""
        self.place_note_id = 0
        if not self.cur or not self.images:
            return False
        spot = None
        if self.layout == "mosaic" and self.mosaic_restore is None:
            spot = self.mosaic_spot()
        elif self.layout == "feed" and self.feed_focus is None:
            spot = self.feed_spot()
        if spot is not None:
            name, into = spot
            self.places_of(self.cur)[self.layout] = [name, round(into, 4),
                                                     self.place_key(self.current or "")]
            self.save_place()
        return False

    def mosaic_spot(self):
        """(first photo of the top row, px scrolled into that row), or None if
        the rows aren't on screen yet."""
        adj = self.mosaic_scroll.get_vadjustment()
        if not self.rows.get_n_items() or not self.mosaic.get_mapped():
            return None
        if adj.get_value() <= 0:
            return "", 0.0                                     # at the very top
        best = self.mosaic_top_row()
        return (self.place_key(best[0]), -best[1]) if best else None

    def mosaic_top_row(self):
        """(first photo of the topmost row on screen, its y in the view), or None."""
        best = None
        for tiles in self.bound.values():
            for t in tiles:
                row = t.get_parent()
                if not t.has_css_class("mosaic-tile") or not row.get_mapped() or row.row is None:
                    continue
                ok, b = row.compute_bounds(self.mosaic)
                if ok and b.get_y() + b.get_height() > 0 and (best is None or b.get_y() < best[1]):
                    best = (row.row.paths[0], b.get_y())
        return best

    def feed_spot(self):
        """(photo at the top of the feed, fraction scrolled into it), or None."""
        if not self.feed_store.get_n_items() or not self.feed.get_mapped():
            return None
        for path, items in self.feed_bound.items():
            for item in items:
                if not item.get_mapped():
                    continue
                ok, b = item.compute_bounds(self.feed)
                h = b.get_height() if ok else 0
                if h and b.get_y() <= 0 < b.get_y() + h:
                    return self.place_key(path), -b.get_y() / h
        return None

    # ----- bringing back -----

    def saved_spot(self, view):
        """The noted (photo, into) for this folder and view, or None if the
        current photo has changed since (then the view shows the current one)."""
        spot = self.config["places"].get(self.cur, {}).get(view)
        if not spot or spot[2] != self.place_key(self.current or ""):
            return None
        if not spot[0]:
            return "", 0.0
        path = self.path_in(spot[0])
        return (path, spot[1]) if path else None

    def restore_mosaic(self, focus):
        """After laying the mosaic out: back to the noted spot, else show `focus`."""
        spot = self.saved_spot("mosaic")
        if spot is None:
            if focus:
                for i in range(self.rows.get_n_items()):
                    if focus in self.rows.get_item(i).paths:
                        self.mosaic.scroll_to(i, Gtk.ListScrollFlags.NONE, None)
                        break
            return
        if not spot[0]:
            self.mosaic_scroll.get_vadjustment().set_value(0)
            return
        self.mosaic_restore = (spot[0], spot[1], 0)
        self.wake_mosaic()

    def hold_mosaic_restore(self):
        """Each frame until done (60 tries at most): scroll so the noted row
        sits at the top, scrolled into by the noted amount."""
        path, into, tries = self.mosaic_restore
        if tries > 60:
            self.mosaic_restore = None
            return
        self.mosaic_restore = (path, into, tries + 1)
        row = next((t.get_parent() for t in self.bound.get(path, ())
                    if t.has_css_class("mosaic-tile") and t.get_parent().get_mapped()), None)
        if row is None:                               # not built yet: bring it into view
            for i in range(self.rows.get_n_items()):
                if path in self.rows.get_item(i).paths:
                    self.mosaic.scroll_to(i, Gtk.ListScrollFlags.NONE, None)
                    break
            return
        ok, b = row.compute_bounds(self.mosaic)
        adj = self.mosaic_scroll.get_vadjustment()
        if not ok or not adj.get_page_size():
            return
        delta = b.get_y() + into
        before = adj.get_value()
        if abs(delta) >= 1:
            adj.set_value(before + delta)
        # Done when there, or as near as it gets (can't scroll further). The latter
        # waits SETTLE_FRAMES: right after a folder opens, rows can hold old places
        # and the list its old length, so "can't scroll" means "not laid out yet".
        if abs(delta) < 1 or (adj.get_value() == before and tries >= SETTLE_FRAMES):
            self.mosaic_restore = None
