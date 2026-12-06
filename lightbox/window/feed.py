"""The vertical feed: one photo per row at full width, its zoom, and loading
sharp (sliced) images at screen resolution."""

from gi.repository import Gdk, GLib, Gtk

from ..config import save_config
from ..constants import FEED_ZOOM_RANGE
from ..media import feed_width_cap, load_feed, turned
from .places import SETTLE_FRAMES

# A pinch starting this soon after a touchpad scroll began is the same gesture
# (the touchpad first reported it as a scroll).
PINCH_AFTER_SCROLL_US = 400_000


class FeedMixin:
    def media_size_of(self, path):
        """Displayed (width, height) from the shapes cache (which keeps them
        unturned), or None."""
        entry = self.dims.get(path)
        if not (entry and entry[1] and entry[2]):
            return None
        return turned((entry[1], entry[2]), self.turn_of(path))

    def media_width(self, path):
        size = self.media_size_of(path)
        return size[0] if size else None

    def layout_feed(self):
        self.feed_store.splice(0, self.feed_store.get_n_items(),
                               [Gtk.StringObject.new(p) for p in self.images])
        if not self.images:
            return
        # Back to the noted place (places.py), else the current photo at the top.
        spot = self.saved_spot("feed")
        if spot is not None and spot[0]:
            self.feed_focus, self.feed_focus_into = spot
        elif spot is not None:
            self.feed_focus, self.feed_focus_into = self.images[0], 0.0
        else:
            self.feed_focus, self.feed_focus_into = self.current, 0.0
        self.feed_focus_tries = 0
        self.wake_feed()

    def feed_scroll_to(self, pos):
        # The list is empty while a folder is measured or another view shows:
        # scroll only once the row exists.
        if pos < self.feed_store.get_n_items():
            self.feed.scroll_to(pos, Gtk.ListScrollFlags.NONE, None)

    # ----- zoom: the column narrows (zoom out) or widens past the view (zoom in) -----

    def feed_row_width(self):
        """Row width when zoomed in (wider than the view), else 0 (the view's)."""
        if self.feed_zoom <= 1.0:
            return 0
        return round(self.feed_scroll.get_width() * self.feed_zoom)

    def on_feed_wheel(self, ctl, _dx, dy):
        if ctl.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK:
            self.set_feed_zoom(self.feed_zoom * 1.15 ** -dy)
            return True
        if self.feed_pinching:
            return True               # mid-pinch: the fingers zoom, not scroll
        # Scrolling wins over holding the zoomed spot; otherwise the two fight
        # for a moment after every zoom.
        self.feed_anchor = None
        return False

    def on_feed_scroll_begin(self, _ctl):
        """A touchpad scroll starts: note the scroll position, in case it is the
        start of a pinch (on_feed_pinch_begin)."""
        self.feed_scroll_began = (GLib.get_monotonic_time(),
                                  self.feed.get_vadjustment().get_value(),
                                  self.feed.get_hadjustment().get_value())

    def on_feed_pinch_begin(self, gesture, _sequence):
        self.feed_pinching = True
        self.feed_pinch_z = self.feed_zoom
        self.feed_anchor = None           # a new pinch picks its own point
        # Claim the fingers: on a touchscreen the list must not scroll with them.
        # Toggling kinetic scrolling stops momentum from a swipe just before.
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        self.feed_scroll.set_kinetic_scrolling(False)
        self.feed_scroll.set_kinetic_scrolling(True)
        # The touchpad can't tell a pinch from a two-finger scroll at first, so a
        # pinch often starts as a short scroll. Take that scroll back.
        began, self.feed_scroll_began = self.feed_scroll_began, None
        if began and GLib.get_monotonic_time() - began[0] < PINCH_AFTER_SCROLL_US:
            self.feed_adjusting = True
            self.feed.get_vadjustment().set_value(began[1])
            self.feed.get_hadjustment().set_value(began[2])
            self.feed_adjusting = False
            # Zoom only after two frames, once the list is laid out at the
            # restored spot, so the point under the fingers is measured right.
            self.feed_pinch_wait = 2
            self.wake_feed()

    def on_feed_pinch(self, gesture, scale):
        # Zoom around the point between the fingers, not the mouse pointer.
        ok, x, y = gesture.get_bounding_box_center()
        at = (x, y) if ok else None
        if self.feed_pinch_wait:
            self.feed_pinch_pending = (scale, at)     # applied after the wait (on_feed_frame)
            return
        self.set_feed_zoom(self.feed_pinch_z * scale, at)

    def set_feed_zoom(self, z, at=None):
        """Zoom the feed to `z`, keeping the photo point under `at` (default:
        the pointer, else the center) in place."""
        lo, hi = FEED_ZOOM_RANGE
        z = max(lo, min(hi, z))
        if abs(z - self.feed_zoom) < 1e-3:
            return
        vw, vh = self.feed_scroll.get_width(), self.feed_scroll.get_height()
        px, py = at or self.feed_pointer or (vw / 2, vh / 2)
        held = self.feed_anchor
        if held is not None and (self.feed_pinching or
                                 (abs(held[3] - px) < 2 and abs(held[1] - py) < 2)):
            # The last step's point is still being moved under the pointer and
            # the rows aren't laid out at the new size yet, so their positions
            # are stale. Keep the same photo point (it follows the fingers).
            anchor, fx = held[0], held[2]
        else:
            # The photo point under the pointer, to keep there.
            anchor = None
            for path, items in self.feed_bound.items():
                for item in items:
                    if not item.get_mapped():
                        continue
                    ok, b = item.compute_bounds(self.feed)
                    if ok and b.get_height() and b.get_y() <= py < b.get_y() + b.get_height():
                        anchor = (path, (py - b.get_y()) / b.get_height())
            hadj = self.feed.get_hadjustment()
            fx = (hadj.get_value() + px) / max(1.0, hadj.get_upper())
        self.feed_zoom = z
        # Save once zooming settles (pinches fire many small steps).
        if self.feed_zoom_save_id:
            GLib.source_remove(self.feed_zoom_save_id)
        self.feed_zoom_save_id = GLib.timeout_add(400, self.save_feed_zoom)
        self.feed_anchor = (anchor, py, fx, px, 0) if anchor else None
        if anchor:
            self.watch_feed_layout()
        for items in self.feed_bound.values():
            for item in items:
                item.queue_resize()
        self.feed.queue_resize()

    def save_feed_zoom(self):
        if self.feed_zoom_save_id:            # also called directly at quit
            GLib.source_remove(self.feed_zoom_save_id)
            self.feed_zoom_save_id = 0
        self.config["feed_zoom"] = round(self.feed_zoom, 4)
        save_config(self.config)
        return False

    def watch_feed_layout(self):
        """Hold the zoomed spot from inside each layout pass, right after the
        rows take their new size and before drawing. A frame later, every zoom
        step would show the photo off its spot for a frame (a wobble while
        pinching). Moving the scroll there makes GTK lay out again before
        drawing, so only the result is seen."""
        clock = self.feed.get_frame_clock()
        if clock is None or self.feed_layout_id:
            return
        self.feed_layout_clock = clock
        self.feed_layout_id = clock.connect("layout", self.on_feed_layout)

    def on_feed_layout(self, clock):
        # Once per frame only. GTK lays out again after the scroll moves, and
        # gives up after 4 passes in a frame, leaving the window unallocated (it
        # stops drawing). One nudge per frame keeps it to 2 passes.
        frame = clock.get_frame_counter()
        if self.feed_anchor is not None and frame != self.feed_layout_frame:
            self.feed_layout_frame = frame
            self.hold_feed_anchor()
        if self.feed_anchor is None and self.feed_layout_id:
            self.feed_layout_clock.disconnect(self.feed_layout_id)
            self.feed_layout_id = 0

    def hold_feed_anchor(self):
        """After a zoom, nudge the scroll so the anchored point stays put. Runs
        in the layout pass (watch_feed_layout); gives up after 30 tries."""
        anchor, py, fx, px, tries = self.feed_anchor
        path, frac = anchor
        self.feed_anchor = (anchor, py, fx, px, tries + 1)
        if tries > 30:
            self.feed_anchor = None
            return
        vadj, hadj = self.feed.get_vadjustment(), self.feed.get_hadjustment()
        want_x = max(0.0, fx * hadj.get_upper() - px)
        dx = want_x - hadj.get_value()
        self.feed_adjusting = True
        if abs(dx) >= 1:
            hadj.set_value(want_x)
        self.feed_adjusting = False
        item = next((i for i in self.feed_bound.get(path, ()) if i.get_mapped()), None)
        if item is None:
            # The photo grew out of view: bring its row back after this layout
            # pass (not inside it), then fine-tune.
            if path in self.image_pos:
                GLib.idle_add(self.feed_scroll_to, self.image_pos[path])   # returns None: runs once
            return
        ok, b = item.compute_bounds(self.feed)
        if not ok or not item.get_height():
            return
        dy = b.get_y() - (py - frac * b.get_height())
        self.feed_adjusting = True
        if abs(dy) >= 1:
            before = vadj.get_value()
            vadj.set_value(before + dy)
            if vadj.get_value() == before:
                dy = 0                      # at the top/bottom limit: as close as possible
        self.feed_adjusting = False
        if abs(dy) < 1 and abs(dx) < 1 and not self.feed_pinching:
            self.feed_anchor = None         # mid-pinch it stays for the next step

    # ----- scrolling -----

    def on_feed_frame(self):
        """Each frame while needed (wake_feed): start a waiting pinch, and bring
        the focus photo to the top. Returns True to run again next frame."""
        if self.feed_pinch_wait:
            self.feed_pinch_wait -= 1
            pending, self.feed_pinch_pending = self.feed_pinch_pending, None
            if self.feed_pinch_wait:
                self.feed_pinch_pending = pending
            elif pending is not None:
                self.set_feed_zoom(self.feed_pinch_z * pending[0], pending[1])
        if self.feed_focus is not None:
            self.hold_feed_focus()
        return self.feed_focus is not None or self.feed_pinch_wait > 0

    def hold_feed_focus(self):
        """Scroll feed_focus to the top of the feed (feed_focus_into of it above
        the top) once its row exists. Gives up after 90 frames."""
        self.feed_focus_tries += 1
        if self.feed_focus_tries > 90 or self.feed_focus not in self.image_pos:
            self.feed_focus = None
            return
        item = next((i for i in self.feed_bound.get(self.feed_focus, ()) if i.get_mapped()), None)
        if item is None:
            self.feed_scroll_to(self.image_pos[self.feed_focus])
            return
        ok, b = item.compute_bounds(self.feed)
        adj = self.feed.get_vadjustment()
        if not ok or not item.get_height() or not adj.get_page_size():
            return                          # not laid out yet
        delta = b.get_y() + self.feed_focus_into * item.get_height()
        before = adj.get_value()
        if abs(delta) >= 1:
            self.feed_adjusting = True
            adj.set_value(before + delta)
            self.feed_adjusting = False
        # Done when there, or as near as possible after SETTLE_FRAMES (places.py).
        if abs(delta) < 1 or (adj.get_value() == before and self.feed_focus_tries >= SETTLE_FRAMES):
            self.feed_focus = None

    def on_feed_scrolled(self, _adj):
        if self.feed_adjusting or self.feed_focus is not None or self.layout != "feed":
            return
        self.note_place_soon()
        # Rows move in the next layout pass; check after it.
        if not self.feed_track_id:
            self.feed_track_id = GLib.timeout_add(40, self._track_feed)

    def _track_feed(self):
        """The photo under the middle of the view becomes the current one."""
        self.feed_track_id = 0
        if self.feed_focus is not None or self.layout != "feed":
            return False
        mid = self.feed.get_height() / 2
        for path, items in self.feed_bound.items():
            for item in items:
                if not item.get_mapped():   # off-screen rows keep stale positions
                    continue
                ok, b = item.compute_bounds(self.feed)
                if ok and b.get_y() <= mid < b.get_y() + b.get_height():
                    if path in self.image_pos:
                        self.select_index(self.image_pos[path], center=False, light=True)
                    return False
        return False

    # ----- sharp images -----

    def request_feed(self, path, need):
        """Get sharp slices for a feed photo at least `need` pixels wide. A cached
        decode within 15% of that is good enough."""
        size = self.media_size_of(path)
        if not size or path not in self.feed_bound:
            return
        need = min(feed_width_cap(size), max(64, int(need)))
        cached = self.feed_cache.get(path)
        if cached and cached[0] * 1.15 >= need:
            for item in list(self.feed_bound.get(path, ())):
                if item.loaded_w != cached[0]:
                    item.set_slices(path, *cached)
            return
        if self.feed_loading.get(path, 0) >= need:
            return
        self.feed_loading[path] = need
        duration = self.durations.get(path)    # known from the thumbnail: saves an ffprobe
        turn, gen = self.turn_of(path), self.decode_gen

        def job():
            result = None
            if path in self.feed_bound:
                try:
                    result = load_feed(path, need, size, duration, turn)
                except Exception:
                    result = None
            GLib.idle_add(self._feed_done, path, need, size, result, turn, gen)

        self.full_pool.submit(job)

    def _feed_done(self, path, need, size, result, turn, gen):
        if self.finished:
            return False
        if gen != self.decode_gen:         # started before a refresh: maybe the old file
            if path in self.feed_bound:
                self.request_feed(path, need)
            return False
        if self.feed_loading.get(path) == need:
            del self.feed_loading[path]
        if result and (size != self.media_size_of(path) or turn != self.turn_of(path)):
            result = None                  # its shape turned meanwhile (thumbs.py, rotate)
        if result:
            self.feed_cache.put(path, result)
            for item in list(self.feed_bound.get(path, ())):
                item.set_slices(path, *result)
        return False
