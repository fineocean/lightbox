"""The folder view: every folder under the current root as a strip of its
photos (widgets/folder_strip.py), pinned folders first, in the sidebar's order.
It is the sidebar widened to the window's right edge, covering the main
header's buttons. The sidebar button (or its shortcut, or Esc) opens it, and
opening a folder narrows it back. Kept across restarts. Nothing is scanned
until it shows."""

from concurrent.futures import ThreadPoolExecutor

from gi.repository import Adw, Gdk, GLib, Gtk

from ..config import save_config
from ..constants import FAVORITES
from ..widgets import FolderStrip

WIDEN_MS = 280
TALL_MIN_PX = 240          # single-row layout: the least a folder (cover + text) shrinks to
OVERVIEW_WHEEL_PX = 120    # single-row layout: one wheel notch scrolls this far sideways


class Clip(Gtk.Widget):
    """Lays its child out at the full window width, however narrow it is
    itself (the rest is cut off), so the strips don't reflow during the slide."""

    def __init__(self, child, on_height=None, **kw):
        super().__init__(overflow=Gtk.Overflow.HIDDEN, **kw)
        self.child = child
        self.on_height, self.height = on_height, None    # told when its height changes
        child.set_parent(self)

    def do_measure(self, orientation, for_size):
        return 0, 0, -1, -1

    def do_size_allocate(self, width, height, baseline):
        if self.on_height and height != self.height:
            self.height = height
            self.on_height(height)
        root = self.get_root()
        full = root.get_width() if root is not None else width
        least = self.child.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
        self.child.allocate(max(width, full, least), height, baseline, None)

    def do_dispose(self):
        if self.child is not None:
            self.child.unparent()
            self.child = None
        Gtk.Widget.do_dispose(self)


class OverviewMixin:
    def build_overview(self):
        """The folder view (filled in by render_overview) and the two black
        panels that widen the sidebar to hold it, placed by place_overlay."""
        self.overview = False
        self.overview_dirty = True     # folders changed since it was last built
        self.overview_tiles = {}       # folder -> FolderStrip
        self.overview_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14,
                                    margin_top=20, margin_bottom=40, margin_start=24,
                                    margin_end=24)
        # Focusable, so the keyboard scrolls it (not the view hidden underneath).
        scroll = self.overview_scroll = Gtk.ScrolledWindow(
            child=self.overview_box, vexpand=True, focusable=True,
            hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.focus_before = None       # what had the keyboard before the folder view
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES,
                                          propagation_phase=Gtk.PropagationPhase.CAPTURE)
        wheel.connect("scroll", self.on_overview_wheel)
        scroll.add_controller(wheel)
        # The strips' folder scans and photos, separate from the views' thumbnails.
        self.overview_pool = ThreadPoolExecutor(max_workers=2)
        self.wide = 0.0                # 0: the sidebar as is, 1: out to the window's edge
        # Over the main header: hides its buttons, but drags (and double-click
        # maximizes) the window like the header it covers.
        self.wide_head = Gtk.WindowHandle(child=Gtk.Box(), css_classes=["wide-cover"],
                                          visible=False)
        self.wide_fill = Gtk.Box(css_classes=["wide-cover"], visible=False)
        # The folder view fades in over the sidebar's list as the sidebar widens.
        self.wide_body = Clip(scroll, on_height=self.on_overview_height,
                              css_classes=["wide-body"], visible=False)
        self.tall_px = 600             # single-row layout: each folder's height (cover + text)
        self.wide_anim = None

    def set_wide(self, value):
        self.wide = value
        shown = value > 0
        for widget in (self.wide_head, self.wide_fill, self.wide_body):
            widget.set_visible(shown)
        self.wide_body.set_opacity(min(1.0, value / 0.6))
        self.overlay_root.queue_allocate()
        if shown and self.overview:
            # The keyboard goes to the folder view, not the view hidden under it.
            focus = self.get_focus()
            if focus is None or not focus.is_ancestor(self.wide_body):
                if focus is not None and focus is not self.overview_scroll:
                    self.focus_before = focus
                self.overview_scroll.grab_focus()

    def widen(self, to, then=None):
        """Slide the sidebar's right edge out to the window's (1) or back (0),
        then call `then`."""
        if self.wide_anim is not None:
            self.wide_anim.pause()
            self.wide_anim = None
        if not self.get_mapped():          # starting up: no slide
            self.set_wide(to)
            if then:
                then()
            return
        target = Adw.CallbackAnimationTarget.new(self.set_wide)
        self.wide_anim = Adw.TimedAnimation.new(self.overlay_root, self.wide, to, WIDEN_MS, target)
        self.wide_anim.set_easing(Adw.Easing.EASE_OUT_CUBIC)
        if then:
            self.wide_anim.connect("done", lambda *_: then())
        self.wide_anim.play()

    def overview_slid_out(self):
        """The sidebar is fully widened: build the strips now if stale. Building
        them during the slide would make it stutter."""
        if not self.overview:
            return
        if self.overview_dirty:
            self.render_overview()
        else:
            for tile in self.overview_tiles.values():
                tile.resume()              # work dropped while it was closed

    def render_overview(self):
        """Rebuild the strips after the folders change. While the folder view
        is closed, only mark them stale."""
        self.overview_dirty = True
        if not self.overview:
            return
        self.overview_dirty = False
        for tile in self.overview_tiles.values():
            tile.retire()                  # drops its queued scans and photos
        child = self.overview_box.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.overview_box.remove(child)
            child = nxt
        self.overview_tiles = {}
        # Pinned folders first (each with a small pin), then the rest, both in
        # the sidebar's order.
        pinned = [r.path for r in self.pinned_grid.rows()]
        rest = [r.path for r in self.folder_grid.rows()]
        tall = self.config["folder_layout"] == "row"
        if tall:
            # Settings > Folder View > Layout > Single Row: tall covers side by
            # side, as high as the view, scrolled sideways.
            holder = Gtk.Box(spacing=16, valign=Gtk.Align.START, css_classes=["folder-row"])
            self.overview_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        else:
            holder = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True,
                                 min_children_per_line=1, max_children_per_line=3,
                                 column_spacing=12, row_spacing=12, css_classes=["folder-strips"])
            self.overview_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        favorites = [FAVORITES] if FAVORITES in self.folder_tiles else []
        for path in favorites + pinned + rest:
            tile = FolderStrip(self, path, self.folder_title(path),
                               self.config["descriptions"].get(path, ""), pinned=path in pinned,
                               tall=tall)
            self.overview_tiles[path] = tile
            holder.append(tile)
        self.overview_box.append(holder)

    def on_overview_height(self, height):
        """The folder view's height changed: the single row's folders fill it
        (less the view's top and bottom margins). They re-measure on the next
        frame, as this runs while the view is being laid out."""
        box = self.overview_box
        px = max(TALL_MIN_PX, height - box.get_margin_top() - box.get_margin_bottom())
        if px == self.tall_px:
            return
        self.tall_px = px

        def resize():
            if self.finished:
                return False
            for tile in self.overview_tiles.values():
                if tile.tall:
                    tile.queue_resize()
            return False
        GLib.idle_add(resize)

    def on_overview_wheel(self, ctl, dx, dy):
        """Single-row layout: the wheel (and an up/down swipe) scrolls sideways."""
        if self.config["folder_layout"] != "row" or abs(dx) >= abs(dy):
            return False                   # sideways already, or the strips scroll down
        adj = self.overview_scroll.get_hadjustment()
        step = OVERVIEW_WHEEL_PX if ctl.get_unit() == Gdk.ScrollUnit.WHEEL else 1
        adj.set_value(adj.get_value() + dy * step)
        return True

    def overview_texts(self, path):
        """A folder was renamed or described: its strip follows."""
        tile = self.overview_tiles.get(path)
        if tile is not None:
            tile.set_texts(self.folder_title(path), self.config["descriptions"].get(path, ""))

    # ----- going in and out -----

    def enter_overview(self):
        if not self.config["roots"] or self.config["folder_view_off"]:
            return
        if not self.overview:
            self.note_place()              # where you were in the folder's view
            self.stop_video()
            self.overview = True
            self.config["overview"] = True
            save_config(self.config)
        if self.layout_switch.get_active_name() is not None:
            # No view is lit in the layout switch while the folder view shows.
            with self.layout_switch.handler_block(self.layout_switch_handler):
                self.layout_switch.set_active(Gtk.INVALID_LIST_POSITION)
        if not self.split.get_show_sidebar():
            self.split.set_show_sidebar(True)   # such as restarting into it with the sidebar closed
        self.widen(1, self.overview_slid_out)

    def end_overview(self):
        """Close the folder view. Returns True if it was showing."""
        if not self.overview:
            return False
        self.overview = False
        self.config["overview"] = False
        before, self.focus_before = self.focus_before, None
        if before is not None and before.get_mapped():
            before.grab_focus()
        else:
            self.set_focus(None)
        self.widen(0)
        if self.config["sidebar_off"]:     # no sidebar to narrow back to: it slides away too
            self.split.set_show_sidebar(False)
        return True

    def leave_overview(self):
        """Back to the current folder in the view that showed before the folder
        view opened (a photo opened from the mosaic stays open), not the
        folder's remembered view."""
        self.set_layout(self.config["layout"], remember=False)
        self.end_overview()                # set_layout skips it when the switch already shows that view

    def open_from_overview(self, path):
        """A folder was clicked in the folder view: open it in its own view."""
        if path != self.cur:
            self.show_folder(path, open_view=True)
        else:
            self.leave_overview()

    def folder_clicked(self, path):
        """A folder row in the sidebar was clicked."""
        if self.overview:
            self.open_from_overview(path)
        elif path != self.cur:
            self.show_folder(path)
