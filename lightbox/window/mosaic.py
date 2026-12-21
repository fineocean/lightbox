"""Measuring photo shapes (cached), laying the mosaic out in justified rows or
a square grid, and the pinned section heading."""

import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor

from gi.repository import Gdk, GLib, Graphene, Gtk

from ..config import save_config
from ..constants import (DIMS_FILE, GRID_COLS_RANGE, MOSAIC_HEADER_PX, MOSAIC_PAD,
                         MOSAIC_ROW_PX, MOSAIC_ROW_RANGE, MOSAIC_SCROLL_PX, MOSAIC_SIZE_STEP)
from ..layout import grid, grid_columns, justify

HOVER_BACK_MS = 500     # hover zoom returns this long after the photo size last changed
from ..media import media_size
from ..widgets import HeaderItem, MosaicRow, RowItem

RESHAPE_SETTLE_MS = 400  # shape fixes from thumbnails: one re-pack once they stop coming
STICKY_FAST_PX = 15     # scrolled more than this in a frame: a push (46 px) lasts
                        # under 3 frames, too short to read as movement


class MosaicMixin:
    # ----- photo shapes, cached in dims.json (cache folder) by mtime -----

    def load_dims(self):
        try:
            with open(DIMS_FILE) as f:
                data = json.load(f)
        except (OSError, ValueError, RecursionError):   # RecursionError: absurdly nested
            return {}
        if not isinstance(data, dict):
            return {}
        # Keep only well-formed entries: [mtime_ns, width, height] as numbers.
        # Older builds also saved failed measurements as [mtime, 0, 0]: dropped,
        # so those files are measured again (once per session, see build_mosaic).
        return {p: list(e) for p, e in data.items()
                if isinstance(p, str) and isinstance(e, list) and len(e) == 3
                and all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in e)
                and e[1] and e[2]}

    def save_dims(self):
        """Best effort: it is a cache, so a full disk or unwritable cache folder
        must not stop the views from showing."""
        if self.dims_dirty:
            try:
                os.makedirs(os.path.dirname(DIMS_FILE), exist_ok=True)
                tmp = DIMS_FILE + ".tmp"
                with open(tmp, "w") as f:
                    json.dump(self.dims, f)
                os.replace(tmp, DIMS_FILE)
                self.dims_dirty = False
            except OSError:
                pass                      # kept dirty: tried again next time

    def build_mosaic(self):
        """Measure every item's shape (cached by mtime), then lay out the
        mosaic or the feed, whichever shows."""
        self.mosaic_gen += 1
        gen, paths, known = self.mosaic_gen, list(self.images), dict(self.dims)
        bad = dict(self.unmeasurable)

        def measure(path):
            if gen != self.mosaic_gen:    # a newer build took over: stop measuring
                return path, None
            try:
                mtime = os.stat(path).st_mtime_ns
            except OSError:
                return path, None
            entry = known.get(path)
            if entry and entry[0] == mtime:
                return path, entry
            if bad.get(path) == mtime:    # failed already this session, unchanged since
                return path, None
            try:
                size = media_size(path)
            except Exception:             # one odd file must not stall the whole view
                size = None
            # [mtime, 0, 0]: couldn't measure (see _dims_done).
            return path, [mtime, int(size[0]), int(size[1])] if size else [mtime, 0, 0]

        def job():
            with ThreadPoolExecutor(max_workers=4) as ex:
                got = dict(ex.map(measure, paths))
            GLib.idle_add(self._dims_done, gen, got)

        threading.Thread(target=job, daemon=True).start()
        # Show the spinner only if measuring takes over 150 ms.
        GLib.timeout_add(150, lambda: gen == self.mosaic_gen and self.mosaic_mode
                         and not self.rows.get_n_items()
                         and self.mosaic_stack.set_visible_child_name("loading"))

    def _dims_done(self, gen, got):
        if self.finished:                  # closing: dims.json is already saved
            return False
        for path, entry in got.items():
            if entry and not (entry[1] and entry[2]):
                # Not saved to dims.json (a later session tries again), and not
                # measured again this session unless the file changes.
                self.unmeasurable[path] = entry[0]
            elif path in self.dims_forgotten:
                # Measured just before housekeeping found it deleted: don't bring it back.
                self.dims_forgotten.discard(path)
            elif entry and self.dims.get(path) != entry:
                old = self.dims.get(path)
                if old and old[0] == entry[0]:
                    # Same file version: the stored shape wins. It may carry a
                    # thumbnail's orientation fix this (older) pass doesn't know.
                    continue
                self.dims[path] = entry
                self.dims_dirty = True
                # Its thumbnail may have come first, when there was no shape to check.
                tex = self.thumbs.get(path)
                if tex is not None and self.fix_orientation(path, tex):
                    self.reshaped(path)
        if gen == self.mosaic_gen and self.layout == "mosaic":
            # Rows page first: laid out under the spinner, the width read 0, and
            # a second full re-pack followed at the real width (check_mosaic_width).
            self.mosaic_stack.set_visible_child_name("rows")
            self.layout_mosaic(focus=self.current, restore=True)
            if self.relayout_id:           # queued by the shape fixes above: just done
                GLib.source_remove(self.relayout_id)
                self.relayout_id = 0
        elif gen == self.mosaic_gen and self.layout == "feed":
            self.layout_feed()
        self.save_dims()
        return False

    def aspect(self, path):
        """Width / height, 1.0 if unknown."""
        size = self.media_size_of(path)              # turned in the app, if it is
        return size[0] / size[1] if size else 1.0

    # ----- rows -----

    def layout_mosaic(self, focus=None, restore=False):
        """Lay the rows out, then scroll to `focus`. With `restore` (opening the
        folder or view), go back to the noted place instead (places.py)."""
        # The stack's page fills it: its width stands in if the rows page isn't
        # allocated yet (just switched from the spinner).
        self.mosaic_width = self.mosaic_scroll.get_width() or self.mosaic_stack.get_width()
        self.mosaic_win_width = self.get_width()
        width = (self.mosaic_width or 900) - 2 * MOSAIC_PAD
        # Sorted by date: sections of a day / month / year, each under its heading.
        sections = self.date_sections()
        if self.config["mosaic_style"] == "grid":     # square tiles
            cols = self.config["grid_cols"]
            pack = lambda paths: grid(paths, width, cols)
        else:                                         # justified rows
            row_px = self.config["mosaic_row_px"] or MOSAIC_ROW_PX
            pack = lambda paths: justify([(p, self.aspect(p)) for p in paths], width, row_px)
        if not sections:                              # by name: one plain mosaic
            items = [RowItem(*band) for band in pack(self.images)]
        else:
            items = []
            for label, paths in sections:
                items.append(HeaderItem(label))
                items.extend(RowItem(*band, label=label) for band in pack(paths))
        self.rows.splice(0, self.rows.get_n_items(), items)
        if restore:
            self.restore_mosaic(focus)
        elif focus:
            for i, band in enumerate(items):
                if focus in band.paths:
                    self.mosaic.scroll_to(i, Gtk.ListScrollFlags.NONE, None)
                    break

    def top_visible_path(self):
        """The first photo at the top of the view (None at the very top): the
        topmost row on screen, else estimated from the scroll fraction."""
        n = self.rows.get_n_items()
        if not n:
            return None
        adj = self.mosaic_scroll.get_vadjustment()
        if adj.get_value() > 0 and self.mosaic.get_mapped():
            top = self.mosaic_top_row()
            if top:
                return top[0]
        span = max(1.0, adj.get_upper() - adj.get_page_size())
        i = min(n - 1, int(adj.get_value() / span * (n - 1) + 0.5))
        if adj.get_value() <= 0:
            return None
        for j in range(i, n):                        # a date heading has no photos: skip it
            row = self.rows.get_item(j)
            if row.paths:
                return row.paths[0]
        return None

    # ----- photo size: zoom shortcuts, Ctrl+scroll and pinch -----
    # The grid steps a column at a time, the mosaic its row height. Kept for
    # all folders (config "grid_cols", "mosaic_row_px"; None: the default).

    def grid_cols_now(self):
        width = (self.mosaic_scroll.get_width() or 900) - 2 * MOSAIC_PAD
        return self.config["grid_cols"] or grid_columns(max(1, width))

    def mosaic_size_step(self, steps):
        """Bigger photos (`steps` > 0) or smaller (< 0); None: the default."""
        if self.config["mosaic_style"] == "grid":
            cols = None if steps is None else min(max(self.grid_cols_now() - steps,
                                                      GRID_COLS_RANGE[0]), GRID_COLS_RANGE[1])
            self.set_mosaic_size("grid_cols", cols)
        else:
            px = None if steps is None else self.clamp_row_px(
                (self.config["mosaic_row_px"] or MOSAIC_ROW_PX) * MOSAIC_SIZE_STEP ** steps)
            self.set_mosaic_size("mosaic_row_px", px)

    @staticmethod
    def clamp_row_px(px):
        return round(min(max(px, MOSAIC_ROW_RANGE[0]), MOSAIC_ROW_RANGE[1]), 1)

    def set_mosaic_size(self, key, value):
        """Re-pack with the new size, keeping the top photo where it is (queue_relayout).
        Saved once the size settles (a pinch sends many small steps)."""
        if value == self.config[key]:
            return
        self.config[key] = value
        self.hold_hover_zoom()
        # One photo stays at the top through a run of size steps: re-taking the
        # top row's first photo each step would creep back a little every time.
        anchor = self.mosaic_size_anchor
        if anchor is None or (anchor and not any(          # moved away another way (keys,
                t.has_css_class("mosaic-tile") and t.get_mapped()   # scrollbar, other folder)
                for t in self.bound.get(anchor, ()))):
            self.mosaic_size_anchor = self.top_visible_path() or ""
        if not self.mosaic_size_relayout_id:
            self.mosaic_size_relayout_id = GLib.timeout_add(60, self._size_relayout)
        if self.mosaic_size_save_id:
            GLib.source_remove(self.mosaic_size_save_id)
        self.mosaic_size_save_id = GLib.timeout_add(400, self.save_mosaic_size)

    def hold_hover_zoom(self, release=True):
        """No hover zoom while resizing (style.css .resizing): it comes back
        HOVER_BACK_MS after the last change, or after the pinch ends."""
        self.mosaic_scroll.add_css_class("resizing")
        if self.hover_back_id:
            GLib.source_remove(self.hover_back_id)
            self.hover_back_id = 0
        if release:
            self.hover_back_id = GLib.timeout_add(HOVER_BACK_MS, self._hover_back)

    def _hover_back(self):
        self.hover_back_id = 0
        if self.mosaic_pinch_base is None:          # still pinching: wait for its end
            self.mosaic_scroll.remove_css_class("resizing")
        return False

    def _size_relayout(self):
        """Re-pack at the new size with the anchor photo's row at the top."""
        self.mosaic_size_relayout_id = 0
        if self.mosaic_mode and self.rows.get_n_items():
            self.layout_mosaic()
            if not self.mosaic_size_anchor:       # was at the very top: stays there
                self.mosaic_scroll.get_vadjustment().set_value(0)
                return False
            # The rows on screen are the old ones until the list lays out again:
            # measuring them would stop the restore in the wrong place. Start it
            # once the new rows are in (two frames on).
            frames = [0]

            def tick(*_a):
                frames[0] += 1
                if frames[0] < 2:
                    return GLib.SOURCE_CONTINUE
                if self.mosaic_size_anchor:
                    self.mosaic_restore = (self.mosaic_size_anchor, 0, 0)
                    self.wake_mosaic()
                return GLib.SOURCE_REMOVE
            self.mosaic.add_tick_callback(tick)
        return False

    def save_mosaic_size(self):
        if self.mosaic_size_save_id:          # also called directly at quit
            GLib.source_remove(self.mosaic_size_save_id)
            self.mosaic_size_save_id = 0
        save_config(self.config)
        return False

    def on_mosaic_wheel(self, ctl, _dx, dy):
        """Ctrl+scroll: up for bigger photos, down for smaller. A wheel notch is
        a step; a touchpad steps every MOSAIC_SCROLL_PX of finger travel."""
        if not ctl.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK:
            self.mosaic_size_anchor = None    # plain scrolling scrolls: a new place
            return False
        if ctl.get_unit() == Gdk.ScrollUnit.WHEEL:
            if dy:
                self.mosaic_size_step(-1 if dy > 0 else 1)
            return True
        self.mosaic_wheel_acc += dy
        while abs(self.mosaic_wheel_acc) >= MOSAIC_SCROLL_PX:
            sign = 1 if self.mosaic_wheel_acc > 0 else -1
            self.mosaic_wheel_acc -= sign * MOSAIC_SCROLL_PX
            self.mosaic_size_step(-sign)
        return True

    def on_mosaic_pinch_begin(self, _gesture, _sequence):
        self.mosaic_pinch_base = (self.grid_cols_now(),
                                  self.config["mosaic_row_px"] or MOSAIC_ROW_PX)
        self.hold_hover_zoom(release=False)

    def on_mosaic_pinch_end(self, *_a):
        self.mosaic_pinch_base = None
        self.hold_hover_zoom()                      # back once the last re-pack settles

    def on_mosaic_pinch(self, _gesture, scale):
        if self.mosaic_pinch_base is None or scale <= 0:
            return
        cols, px = self.mosaic_pinch_base
        if self.config["mosaic_style"] == "grid":
            self.set_mosaic_size("grid_cols", min(max(round(cols / scale), GRID_COLS_RANGE[0]),
                                                  GRID_COLS_RANGE[1]))
        else:
            self.set_mosaic_size("mosaic_row_px", self.clamp_row_px(px * scale))

    def queue_relayout(self, settle=False):
        """Re-pack the mosaic 120 ms from now, keeping the scroll place. With
        `settle` (shapes fixed as thumbnails stream in), wait until none came
        for RESHAPE_SETTLE_MS: each re-pack moves every photo, and one per
        thumbnail made the mosaic flash over and over."""
        if self.relayout_id:
            if not settle:
                return
            GLib.source_remove(self.relayout_id)

        def run():
            self.relayout_id = 0
            if self.mosaic_mode and self.rows.get_n_items():
                # Keep the exact spot (or the one being restored).
                pending = self.mosaic_restore
                spot = None if pending else self.mosaic_spot()
                self.layout_mosaic(focus=self.top_visible_path() if not (pending or spot) else None)
                if pending:
                    self.mosaic_restore = (pending[0], pending[1], 0)
                elif spot and spot[0]:
                    path = self.path_in(spot[0])
                    if path:
                        self.mosaic_restore = (path, spot[1], 0)
                if self.mosaic_restore is not None:
                    self.wake_mosaic()
            return False
        self.relayout_id = GLib.timeout_add(RESHAPE_SETTLE_MS if settle else 120, run)

    def on_mosaic_frame(self):
        """Each frame while needed (wake_mosaic): restore a noted spot, or keep
        a sidebar slide zooming about the top. Returns True to run again."""
        if self.mosaic_restore is not None:
            self.hold_mosaic_restore()
        if self.zoom_hold is not None:
            self.hold_zoom()
        return self.mosaic_restore is not None or self.zoom_hold is not None

    # ----- sidebar slides: the mosaic zooms about its top edge -----
    #
    # While the sidebar slides, the rows keep their photos and only scale with
    # the width (check_mosaic_width). Left alone, GTK's list keeps one row near
    # the top fixed and the others close in on it from above and below, a
    # wobble. Instead the point at the view's top stays put, so the whole
    # mosaic zooms in or out from there. Each frame a fully visible row is made
    # the list's anchor where it is (scroll_to on a visible row doesn't move
    # it); then, in that frame's layout, the scroll is corrected
    # (keep_zoom_pivot) before the rows are placed.

    def rows_on_screen(self):
        """{row item: (y, height, width)} of the rows laid out now, headings included."""
        out = {}
        child = self.mosaic.get_first_child()
        while child is not None:
            row = child.get_first_child()
            if isinstance(row, MosaicRow) and row.row is not None and row.get_mapped():
                ok, b = row.compute_bounds(self.mosaic)
                if ok:
                    out[row.row] = (b.get_y(), b.get_height(), b.get_width())
            child = child.get_next_sibling()
        return out

    def start_zoom(self):
        """The sidebar starts to slide: note the point at the view's top."""
        self.zoom_hold = None
        if not hasattr(self, "rows"):      # still building the window
            return
        if not (self.mosaic_mode and self.rows.get_n_items() and self.mosaic.get_mapped()) \
                or self.mosaic_restore is not None:
            return
        rows = self.rows_on_screen()
        tops = [r for r, (y, h, _w) in rows.items() if y <= 0 < y + h]
        if not tops:
            return
        top = tops[0]
        y, h, w = rows[top]
        below = sorted(v[0] - (y + h) for v in rows.values() if v[0] >= y + h)
        self.zoom_hold = {"top": top, "into": -y / h if h else 0.0,
                          "pad": self.mosaic.get_width() - w,
                          "gap": below[0] if below else 0,
                          "width": self.mosaic.get_width(), "still": 0, "anchor": None}
        self.anchor_zoom(rows)
        self.wake_mosaic()

    def anchor_zoom(self, rows):
        """Make the first fully visible row the list's anchor, where it is now."""
        page = self.mosaic.get_height()
        full = [r for r, (y, h, _w) in rows.items() if y >= 0 and y + h <= page]
        if not full:
            self.zoom_hold["anchor"] = None
            return
        row = min(full, key=lambda r: rows[r][0])
        found, pos = self.rows.find(row)
        if found:
            self.zoom_hold["anchor"] = (row, rows[row][0])
            self.mosaic.scroll_to(pos, Gtk.ListScrollFlags.NONE, None)

    def hold_zoom(self):
        """Each frame of the slide; done once the width holds still."""
        hold = self.zoom_hold
        width = self.mosaic.get_width()
        if width == hold["width"]:
            hold["still"] += 1
            if hold["still"] >= 6 or not self.mosaic_mode:
                self.zoom_hold = None
                return
        else:
            hold["width"], hold["still"] = width, 0
        self.anchor_zoom(self.rows_on_screen())

    def keep_zoom_pivot(self, adj):
        """(The mosaic's vadjustment "changed", inside the list's layout, before
        it places its rows.) Scroll so the noted top point stays at the top."""
        hold = self.zoom_hold
        if hold is None or hold["anchor"] is None:
            return
        anchor, anchor_y = hold["anchor"]
        found_top, i = self.rows.find(hold["top"])
        found_anchor, j = self.rows.find(anchor)
        if not (found_top and found_anchor) or j < i:
            return
        width = self.mosaic.get_width() - hold["pad"]
        size = lambda item: max(1, round(item.height_for(width)))   # as MosaicRow measures
        y = -hold["into"] * size(hold["top"])          # where the anchor row should be
        for k in range(i, j):
            y += size(self.rows.get_item(k)) + hold["gap"]
        adj.set_value(adj.get_value() + anchor_y - y)

    # ----- the pinned section heading -----

    def update_sticky(self):
        """Scrolled, or the rows changed: re-place the pinned heading. It is placed
        in the overlay's layout (place_sticky), right after the rows, so it
        matches them in the same frame."""
        self.sticky.set_visible(bool(self.mosaic_mode and self.rows.get_n_items()
                                     and self.rows.get_item(0).header is not None))
        self.mosaic_overlay.queue_allocate()

    def place_sticky(self, _overlay, widget, rect):
        """Pin the heading of the section at the top of the mosaic. While the
        real heading is on screen it sits exactly on it; once that scrolls past,
        it stays at the top; the next section's heading pushes it up and out."""
        if widget is not self.sticky:
            return False
        rect.x = MOSAIC_PAD
        rect.width = max(1, self.mosaic_scroll.get_width() - 2 * MOSAIC_PAD)
        rect.height = MOSAIC_HEADER_PX
        rect.y = -2 * MOSAIC_HEADER_PX          # out of sight unless placed below
        # Rows on screen, top to bottom: (y, height, item), as just laid out.
        rows = []
        child = self.mosaic.get_first_child()
        while child is not None:
            row = child.get_first_child()
            if isinstance(row, MosaicRow) and row.row is not None and row.get_mapped():
                ok, p = row.compute_point(self.mosaic_scroll, Graphene.Point())
                if ok:
                    rows.append((p.y, row.get_height(), row.row))
            child = child.get_next_sibling()
        rows.sort(key=lambda r: r[0])
        # The section at the top edge (a heading row belongs to its own section).
        top = next((r for r in rows if r[0] + r[1] > 0), None)
        if top is None or not top[2].label:
            return True
        label = top[2].label
        if self.sticky_label.get_label() != label:
            # Changed here, so the new text is drawn this frame (StickyTitle
            # only redraws; nothing is laid out again).
            self.sticky_label.set_label(label)
        own = next((ry for ry, _h, item in rows if item.header is not None
                    and item.label == label), None)
        nxt = next((ry for ry, _h, item in rows if item.header is not None
                    and item.label != label and ry > 0), None)
        y = own if own is not None and own > 0 else 0
        if nxt is not None:
            y = min(y, nxt - MOSAIC_HEADER_PX)
        rect.y = round(y)
        # Scrolling fast, a push lasts about a frame, and the outgoing name half
        # pushed out above the next one reads as a blink. Then it is pushed out
        # as a plain strip (still covering the photos), without its name.
        # Speed is per frame, not per call: the overlay can lay out twice a frame.
        value = self.mosaic_scroll.get_vadjustment().get_value()
        clock = self.mosaic_overlay.get_frame_clock()
        frame = clock.get_frame_counter() if clock else 0
        if frame != getattr(self, "sticky_frame", None):
            self.sticky_frame = frame
            self.sticky_prev_value = getattr(self, "sticky_value", value)
        self.sticky_value = value
        speed = abs(value - self.sticky_prev_value)
        self.sticky_label.set_quiet(y < 0 and speed > STICKY_FAST_PX)
        return True

    def check_mosaic_width(self):
        """A row was laid out (MosaicRow.do_size_allocate). Re-pack the rows only
        when the window was resized, or the first layout guessed the width.
        Sidebar slides only scale the rows."""
        width = self.mosaic_scroll.get_width()
        if self.mosaic_mode and self.rows.get_n_items() and width:
            win_w = self.get_width()
            if not self.mosaic_width or win_w != self.mosaic_win_width:
                self.mosaic_width = width
                self.mosaic_win_width = win_w
                self.queue_relayout()
