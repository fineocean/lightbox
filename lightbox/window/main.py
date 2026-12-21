"""Building the window: sidebar, stage, strip, mosaic and feed, plus the
buttons that float over the headers (sidebar button, folder picker, main
menu, layout switch)."""

import os
import threading
from concurrent.futures import ThreadPoolExecutor

from gi.repository import Adw, Gio, GLib, Gtk, Pango

from ..config import load_config, save_config
from ..constants import APP_ID, APP_NAME, HEART_OUTLINE_ICON
from ..constants import FEED_MEMORY, FULL_MEMORY, PLAYBACK, STRIP_PX, STRIP_SNAP_MS, THUMB_DISK, THUMB_MEMORY
from ..media import stop_all, trim_cache
from ..util import LRU, inside, texture_bytes
from ..widgets import FeedItem, FolderList, MosaicRow, RowItem, StickyOverlay, StickyTitle, StripTile, ZoomView
from .chrome import ChromeMixin
from .dialogs import DialogsMixin
from .favorites import FavoritesMixin
from .feed import FeedMixin
from .folder_order import FolderOrderMixin
from .folders import FoldersMixin
from .mosaic import MosaicMixin
from .menus import MenusMixin
from .overview import OverviewMixin
from .photo import PhotoMixin
from .places import PlacesMixin
from .sorting import SortingMixin
from .thumbs import ThumbsMixin
from .views import ViewsMixin


class LightboxWindow(ChromeMixin, FoldersMixin, FolderOrderMixin, OverviewMixin, ViewsMixin, PhotoMixin,
                     MosaicMixin, SortingMixin, PlacesMixin, FeedMixin, ThumbsMixin, FavoritesMixin,
                     MenusMixin, DialogsMixin, Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=APP_NAME, default_width=1240, default_height=800)
        self.config = load_config()
        self.thumb_pool = ThreadPoolExecutor(max_workers=max(2, (os.cpu_count() or 4) // 2))
        self.full_pool = ThreadPoolExecutor(max_workers=2)
        self.thumbs = LRU(THUMB_MEMORY, weigh=texture_bytes)   # photo/video path -> texture
        self.durations = {}        # video path -> seconds
        self.full = LRU(FULL_MEMORY, weigh=texture_bytes)   # holds current + both neighbors
        self.bound = {}            # photo/video path -> set of StripTiles showing it
        # path -> [mtime_ns, width, height]: displayed sizes, cached in dims.json
        self.dims = self.load_dims()
        self.dims_dirty = False
        self.unmeasurable = {}     # path -> mtime of a file that couldn't be measured
        self.dims_forgotten = set()   # deleted files housekeeping dropped from dims
        self.mosaic_gen = 0
        self.mosaic_width = 0
        self.mosaic_win_width = 0
        self.relayout_id = 0
        self.anim_gen = 0
        self.anim_iter = None
        self.anim_timer = 0
        self.presented = None      # path fully shown in the main view (not a scroll preview)
        self.image_pos = {}        # path -> index in self.images
        self.feed_bound = {}       # path -> set of FeedItems showing it
        # path -> (decoded width, [(texture, height)]), limited by memory used
        self.feed_cache = LRU(FEED_MEMORY,
                              weigh=lambda v: sum(texture_bytes(t) for t, _h in v[1]))
        self.feed_loading = {}     # path -> width being decoded
        self.feed_focus = None     # path the feed should scroll to the top of the view
        self.feed_focus_tries = 0
        self.feed_adjusting = False
        self.feed_track_id = 0
        self.zoom_path = None
        self.feed_zoom = self.config["feed_zoom"]
        self.feed_zoom_save_id = 0
        self.setup_menus()         # which of our popup menus are up (menus.py)
        self.feed_anchor = None    # (path, fraction down that photo, view y) to hold while zooming
        self.feed_pointer = None
        self.folders = []          # (folder, cover) found under the current root
        self.folder_tiles = {}     # folder path -> FolderRow
        self.cover_tiles = {}      # cover image path -> FolderRow
        self.folder_covers = {}    # folder path -> its cover image (render_folders)
        self.pending = set()       # thumbnails being loaded
        self.failed = set()        # thumbnails that couldn't be made (not retried until refresh)
        self.place_save_id = 0     # pending save of "where you were"
        self.full_loading = set()  # full images being loaded
        self.decode_gen = 0        # a refresh bumps it: loads started before are stale
        self.root = self.cur = None
        self.scan_gen = 0
        self.images = []
        self.index = -1

        self.build_sidebar()
        self.build_main()
        self.setup_places()               # where you were, per folder and view (places.py)
        self.split = Adw.OverlaySplitView(sidebar=self.sidebar_view, content=self.main_view,
                                          min_sidebar_width=270, max_sidebar_width=340,
                                          sidebar_width_fraction=0.23,
                                          show_sidebar=self.config["sidebar"]
                                          and not self.config["sidebar_off"])
        self.split.connect("notify::show-sidebar", self.on_sidebar_toggled)
        # The sidebar button stays at the window's top-left corner, on a black
        # panel that hides whatever slides under it. It cycles through the view
        # alone, the view with the sidebar, and the folder view.
        toggle = self.sidebar_btn = Gtk.Button(
            icon_name="sidebar-show-symbolic", action_name="win.toggle-sidebar",
            css_classes=["hamburger"])               # tooltip: keys_changed
        self.hamburger_panel = Gtk.Box(css_classes=["hamburger-panel"], halign=Gtk.Align.START,
                                       valign=Gtk.Align.START, height_request=46)
        self.hamburger_panel.append(toggle)
        root = Gtk.Overlay(child=self.split)
        root.add_overlay(self.layout_switch)
        # The folder view: the sidebar widened to the window's right edge (overview.py).
        root.add_overlay(self.wide_head)
        root.add_overlay(self.wide_fill)
        root.add_overlay(self.wide_body)
        # The sidebar header's picker and menu button are overlays too, so they
        # follow the widened sidebar (the picker stays centered in it).
        root.add_overlay(self.picker)
        root.add_overlay(self.menu_btn)
        root.add_overlay(self.hamburger_panel)
        # All are placed in the same layout pass as the sliding sidebar, not a
        # frame later, so they never lag behind its edge.
        root.connect("get-child-position", self.place_overlay)
        self.set_content(root)
        self.overlay_root = root
        self.header_y = 0          # the headers' slide offset (0 shown, -46 hidden)
        self.header_tick = 0
        self.header_tick_frames = 0
        self.last_header_y = 0

        self.add_simple("add", self.add_roots)
        self.add_simple("refresh", self.refresh)
        self.add_simple("toggle-sidebar", self.toggle_sidebar)
        self.add_simple("restore-excluded", self.restore_excluded)
        self.add_simple("pin", self.toggle_pin, "s")
        self.add_simple("exclude", self.exclude, "s")
        self.add_simple("set-cover", self.set_cover, "s")
        self.setup_sorting()              # name / date sort (sorting.py)
        self.add_simple("describe", self.edit_description, "s")
        self.add_simple("rename", self.edit_title, "s")
        self.add_simple("reset-folder-order", self.reset_folder_order)
        self.add_simple("about", self.show_about)
        self.add_simple("shortcuts", self.show_shortcuts)
        self.add_simple("settings", self.show_settings)
        self.add_simple("toggle-fullscreen", self.toggle_fullscreen)
        # Keys: all through on_key (chrome.py), so they can be changed (Keyboard Shortcuts).
        self.keymap = {}
        self.keys_changed()
        self.headers_shown = True
        self.connect("notify::fullscreened", self.on_fullscreen_changed)
        # Closing the window is how the app quits, and the window is gone by the
        # time the app shuts down: save and stop everything here.
        self.finished = False
        self.connect("close-request", lambda *_a: self.finish() or False)
        # Destroyed without closing: "unrealize" comes while its widgets are
        # still intact ("destroy" only once the last reference goes, maybe never).
        self.connect("unrealize", lambda *_a: self.finish())
        pointer = Gtk.EventControllerMotion(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        pointer.connect("motion", self.on_window_motion)
        self.add_controller(pointer)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.on_key)
        self.add_controller(keys)

        self.rebuild_roots(self.config.get("root"), self.config.get("cur"),
                           self.config.get("photo"))
        if self.config["overview"]:
            self.enter_overview()          # the folder view was showing at quit
        # Housekeeping off the main thread: trim the thumbnail cache, forget the
        # sizes and dates of photos that no longer exist.
        # It gets copies of the path lists: dims/taken change on this thread.
        threading.Thread(target=self.housekeeping,
                         args=(list(self.config["roots"]), list(self.dims), list(self.taken),
                               list(self.config["turns"]), list(self.config["favorites"])),
                         daemon=True).start()

    def finish(self):
        """Closing: save where you were and stop the workers. Runs once."""
        if self.finished:
            return
        self.finished = True
        # Stop the video player before GStreamer shuts down: exit crashes otherwise.
        self.stop_video()
        if self.feed_zoom_save_id:            # a zoom change not saved yet
            self.save_feed_zoom()
        if self.mosaic_size_save_id:          # a photo size change not saved yet
            self.save_mosaic_size()
        # Timers that only redraw or re-lay out: nothing to do once closing.
        for attr in ("place_note_id", "hover_back_id", "mosaic_size_relayout_id",
                     "relayout_id", "feed_track_id", "snap_id", "anim_timer"):
            sid = getattr(self, attr, 0)
            setattr(self, attr, 0)
            source = GLib.MainContext.default().find_source_by_id(sid) if sid else None
            if source is not None:             # not fired yet
                source.destroy()
        self.note_place()                     # the scroll position right now
        self.flush_place()
        self.save_dims()
        for pool in (self.thumb_pool, self.full_pool, self.overview_pool):
            pool.shutdown(wait=False, cancel_futures=True)
        self.stop_dates()                     # a dates.json write still finishes
        stop_all()                            # kill ffmpeg instead of waiting for it

    def housekeeping(self, roots, dims_paths, taken_paths, turn_paths, favorite_paths):
        trim_cache(THUMB_DISK)
        # A root that is missing now (a drive not plugged in) keeps its photos'
        # entries, so they need no measuring again when it is back.
        away = [r for r in roots if not os.path.isdir(r)]
        gone = [p for p in dims_paths
                if not any(inside(p, r) for r in away) and not os.path.exists(p)]
        if gone:
            GLib.idle_add(self.forget_dims, gone)
        gone = [p for p in taken_paths
                if not any(inside(p, r) for r in away) and not os.path.exists(p)]
        if gone:
            GLib.idle_add(self.forget_taken, gone)
        gone = [p for p in turn_paths
                if not any(inside(p, r) for r in away) and not os.path.exists(p)]
        if gone:
            GLib.idle_add(self.forget_turns, gone)
        gone = [p for p in favorite_paths
                if not any(inside(p, r) for r in away) and not os.path.exists(p)]
        if gone:
            GLib.idle_add(self.forget_favorites, gone)

    def forget_turns(self, paths):
        """Photos that are gone lose their turn (a new file there starts upright)."""
        turns = self.config["turns"]
        dropped = [p for p in paths if p in turns and not os.path.exists(p)]
        for p in dropped:
            del turns[p]
        if dropped:
            save_config(self.config)
        return False

    def forget_dims(self, paths):
        for p in paths:
            if p in self.dims and not os.path.exists(p):
                del self.dims[p]
                self.dims_dirty = True
                self.dims_forgotten.add(p)     # a measuring pass may still bring it
        self.save_dims()
        return False

    def add_simple(self, name, cb, param=None):
        """Add window action win.`name` calling cb (with the unpacked parameter
        if `param`, a GVariant type string, is given)."""
        act = Gio.SimpleAction.new(name, GLib.VariantType.new(param) if param else None)
        if param:
            act.connect("activate", lambda _a, v: cb(v.unpack()))
        else:
            act.connect("activate", lambda *_a: cb())
        self.add_action(act)

    # ----- building -----

    def build_sidebar(self):
        # The folder picker: the current root's name with a chevron.
        self.root_label = Gtk.Label(label=APP_NAME, ellipsize=Pango.EllipsizeMode.END)
        picker_box = Gtk.Box(spacing=6)
        picker_box.append(self.root_label)
        picker_box.append(Gtk.Image(icon_name="pan-down-symbolic"))

        self.root_list = Gtk.ListBox(css_classes=["navigation-sidebar"],
                                     selection_mode=Gtk.SelectionMode.NONE)
        self.root_list.connect("row-activated", self.on_root_row)
        add_btn = Gtk.Button(css_classes=["flat"])
        add_box = Gtk.Box(spacing=12, margin_start=4)
        add_box.append(Gtk.Image(icon_name="list-add-symbolic"))
        add_box.append(Gtk.Label(label="Add Folder…", xalign=0))
        add_btn.set_child(add_box)
        add_btn.connect("clicked", lambda *_: (self.root_popover.popdown(), self.add_roots()))
        self.restore_btn = Gtk.Button(css_classes=["flat"], visible=False)
        restore_box = Gtk.Box(spacing=12, margin_start=4)
        restore_box.append(Gtk.Image(icon_name="view-reveal-symbolic"))
        restore_box.append(Gtk.Label(label="Show Excluded Folders", xalign=0))
        self.restore_btn.set_child(restore_box)
        self.restore_btn.connect("clicked", lambda *_: (self.root_popover.popdown(),
                                                        self.restore_excluded()))
        pop_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, width_request=280)
        pop_box.append(self.root_list)
        self.root_list_sep = Gtk.Separator()
        pop_box.append(self.root_list_sep)
        pop_box.append(add_btn)
        pop_box.append(self.restore_btn)
        self.root_popover = Gtk.Popover(child=pop_box, css_classes=["root-popover"])
        self.picker = Gtk.MenuButton(child=picker_box, popover=self.root_popover,
                                     css_classes=["flat", "root-picker"],
                                     tooltip_text="Switch or Add Folders")

        self.picker.set_halign(Gtk.Align.START)          # placed by place_overlay()
        self.picker.set_valign(Gtk.Align.START)
        header = Adw.HeaderBar(title_widget=Gtk.Box())

        # Folder rows: pinned first, then the rest. Each list reorders by dragging
        # (widgets/folder_list.py, window/folder_order.py).
        # Favorites (Settings), above them all, on its own.
        self.fav_grid = FolderList(css_classes=["folders"], visible=False)
        self.fav_sep = Gtk.Separator(css_classes=["pin-sep"], visible=False)
        self.pinned_grid = FolderList(self.folders_reordered, css_classes=["folders"])
        self.pin_sep = Gtk.Separator(css_classes=["pin-sep"])
        self.folder_grid = FolderList(self.folders_reordered, css_classes=["folders", "rest"])
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        col.append(self.fav_grid)
        col.append(self.fav_sep)
        col.append(self.pinned_grid)
        col.append(self.pin_sep)
        col.append(self.folder_grid)
        self.sidebar_scroll = Gtk.ScrolledWindow(
            child=col, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER,
            vscrollbar_policy=Gtk.PolicyType.EXTERNAL, css_classes=["sidebar-body"])
        self.sidebar_view = Adw.ToolbarView(content=self.sidebar_scroll)
        self.sidebar_view.add_top_bar(header)

    def build_main(self):
        self.heading = Adw.WindowTitle()
        header = Adw.HeaderBar(title_widget=self.heading, css_classes=["main-header"])
        # Keeps the title clear of the sidebar button and layout switch, which
        # float over the header's left end (sized by place_overlay).
        self.head_spacer = Gtk.Box()
        header.pack_start(self.head_spacer)
        # The main menu: at the sidebar header's right end, following the sidebar's
        # edge (in the folder view, the header's right end).
        app_menu = Gio.Menu()
        app_menu.append("Settings", "win.settings")
        app_menu.append("Keyboard Shortcuts", "win.shortcuts")
        app_menu.append(f"About {APP_NAME}", "win.about")
        self.menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic", tooltip_text="Main Menu",
                                       menu_model=app_menu, css_classes=["flat", "app-menu"],
                                       halign=Gtk.Align.START, valign=Gtk.Align.START)
        self.sort_btn = self.sort_button()      # name / day / month / year (sorting.py)
        header.pack_end(self.sort_btn)
        # Rotate: single view only, photos only (update_rotate_btn); left of Sort.
        self.rotate_btn = Gtk.Button(icon_name="object-rotate-right-symbolic",
                                     css_classes=["flat"], visible=False)   # tooltip: keys_changed
        self.rotate_btn.connect("clicked", lambda _b: self.rotate(90))
        header.pack_end(self.rotate_btn)
        # Favorite (Settings > Favorites): single view only (update_heart_btn); left of Rotate.
        self.heart_btn = Gtk.Button(icon_name=HEART_OUTLINE_ICON, css_classes=["flat"],
                                    visible=False)
        self.heart_btn.connect("clicked", lambda _b: self.toggle_favorite())
        header.pack_end(self.heart_btn)
        self.layout_switch = Adw.ToggleGroup(css_classes=["flat", "layout-switch"])   # placed by place_overlay()
        # Tooltips (with each view's key): keys_changed.
        self.layout_switch.add(Adw.Toggle(name="single", icon_name="image-x-generic-symbolic"))
        self.layout_switch.add(Adw.Toggle(name="mosaic", child=self.mosaic_style_switch()))
        self.layout_switch.add(Adw.Toggle(name="feed", icon_name="view-continuous-symbolic"))
        # Mark the mosaic's button (the group child holding the style icons): it
        # keeps the plain checked shade behind its two icons (style.css).
        button = self.style_box
        while button is not None and button.get_parent() is not self.layout_switch:
            button = button.get_parent()
        if button is not None:
            button.add_css_class("mosaic-toggle")
        self.layout_switch.set_active_name(self.config["layout"])
        self.layout_remember = True
        self.layout_switch_handler = self.layout_switch.connect("notify::active-name",
                                                                self.on_layout_switched)
        self.layout_switch.connect("notify::active-name", lambda *_: self.show_mosaic_style())
        self.show_mosaic_style()

        # Stage: the single view's photo or video.
        self.picture = Gtk.Picture(can_shrink=True)
        self.zoom = ZoomView(self.picture)
        self.zoom.add_css_class("stage")
        self.stage_stack = Gtk.Stack()
        self.stage_stack.add_named(self.zoom, "picture")
        stage = Gtk.Overlay(child=self.stage_stack)
        if PLAYBACK:
            self.video = Gtk.Video(autoplay=True, loop=True, hexpand=True, vexpand=True,
                                   css_classes=["stage"],
                                   graphics_offload=Gtk.GraphicsOffloadEnabled.ENABLED)
            self.stage_stack.add_named(self.video, "video")
        else:
            # No player in this build: a video shows a still frame, and this
            # button (or Space / Enter) opens it in the system's video player.
            self.video = None
            self.play_btn = Gtk.Button(icon_name="media-playback-start-symbolic",
                                       tooltip_text="Open in Video Player (Space or Enter)",
                                       css_classes=["osd", "circular", "play-out"],
                                       halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
                                       visible=False)
            self.play_btn.connect("clicked", lambda *_: self.toggle_play())
            stage.add_overlay(self.play_btn)
        self.prev_btn = Gtk.Button(icon_name="go-previous-symbolic", css_classes=["osd", "circular"],
                                   halign=Gtk.Align.START, valign=Gtk.Align.CENTER, margin_start=20)
        self.next_btn = Gtk.Button(icon_name="go-next-symbolic", css_classes=["osd", "circular"],
                                   halign=Gtk.Align.END, valign=Gtk.Align.CENTER, margin_end=20)
        self.prev_btn.connect("clicked", lambda *_: self.step(-1))
        self.next_btn.connect("clicked", lambda *_: self.step(1))
        stage.add_overlay(self.prev_btn)
        stage.add_overlay(self.next_btn)
        dbl = Gtk.GestureClick()
        dbl.connect("pressed", lambda _g, n, *_a: n == 2 and self.toggle_fullscreen())
        self.stage_stack.add_controller(dbl)

        # Strip: a film strip under a fixed center frame. The model is
        # ["", *media, ""]; the "" rows are spacers half the strip wide, so the
        # first and last items reach the center. Item i is centered at scroll i * pitch.
        self.store = Gio.ListStore(item_type=Gtk.StringObject)
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", lambda _f, item: item.set_child(StripTile()))
        factory.connect("bind", self.on_strip_bind)
        factory.connect("unbind", self.on_strip_unbind)
        self.strip = Gtk.ListView(model=Gtk.NoSelection(model=self.store), factory=factory,
                                  orientation=Gtk.Orientation.HORIZONTAL, css_classes=["strip"],
                                  single_click_activate=True)
        self.strip.connect("activate", lambda _l, pos: self.select_index(pos - 1))
        strip_scroll = Gtk.ScrolledWindow(child=self.strip, hexpand=True,
                                          vscrollbar_policy=Gtk.PolicyType.NEVER,
                                          hscrollbar_policy=Gtk.PolicyType.EXTERNAL)
        self.strip_adj = self.strip.get_hadjustment()
        self.strip_adj.connect("value-changed", self.on_strip_scrolled)
        self.strip_anim = Adw.TimedAnimation.new(
            self.strip, 0, 0, STRIP_SNAP_MS, Adw.PropertyAnimationTarget.new(self.strip_adj, "value"))
        self.strip_anim.set_easing(Adw.Easing.EASE_OUT_CUBIC)
        self.strip_anim.connect("done", lambda _a: self._strip_settled())
        # The strip only rests on photo centers. Scrolling moves an aim point and
        # the strip glides to the photo nearest it. One wheel notch is one photo.
        self.strip_aim = None          # aim point in scroll px (None: start from current photo)
        self.strip_touching = False
        strip_scroll.set_kinetic_scrolling(False)
        wheel = Gtk.EventControllerScroll(
            flags=Gtk.EventControllerScrollFlags.BOTH_AXES | Gtk.EventControllerScrollFlags.KINETIC,
            propagation_phase=Gtk.PropagationPhase.CAPTURE)
        wheel.connect("scroll", self.on_strip_wheel)
        wheel.connect("scroll-end", lambda *_a: self.on_strip_release())
        wheel.connect("decelerate", self.on_strip_fling)
        strip_scroll.add_controller(wheel)
        # Touchscreen: dragging scrolls the strip directly, and the scroll
        # position picks the photo (on_strip_scrolled).
        self.strip_dragging = False
        drag = Gtk.GestureDrag(propagation_phase=Gtk.PropagationPhase.CAPTURE, touch_only=True)
        drag.connect("drag-begin", lambda *_a: setattr(self, "strip_dragging", True))
        drag.connect("drag-end", lambda *_a: setattr(self, "strip_dragging", False))
        strip_scroll.add_controller(drag)
        # Shown again (fullscreen bottom edge, back to the single view), the strip
        # can hold another folder's scroll position: re-center it.
        self.strip.connect("map", lambda _s: self.recenter_strip())
        # Resized: the end spacers follow the strip's width (on_strip_frame).
        self.strip_adj.connect("changed", lambda _a: self.wake_strip())
        self.strip_tick_id = self.mosaic_tick_id = self.feed_tick_id = 0
        self.pad_tiles = set()
        self.pad_w = 0
        self.strip_centering = False
        self.pending_center = None
        self.pending_hold = 0      # frames the pending center has held (see on_strip_tick)
        self.snap_id = 0
        focus = Gtk.Box(css_classes=["strip-focus"], can_target=False,
                        halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        focus.set_size_request(STRIP_PX + 8, STRIP_PX + 8)
        strip_overlay = Gtk.Overlay(child=strip_scroll, hexpand=True)
        strip_overlay.add_overlay(focus)
        self.strip_box = Gtk.Box(css_classes=["strip-box"])
        self.strip_box.append(strip_overlay)

        photo = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        photo.append(stage)
        # In fullscreen the strip tucks away and slides up from the bottom edge.
        self.strip_reveal = Gtk.Revealer(child=self.strip_box, reveal_child=True,
                                         transition_type=Gtk.RevealerTransitionType.SLIDE_UP,
                                         transition_duration=200)
        photo.append(self.strip_reveal)

        # Mosaic: a virtualized list of justified rows and section headings.
        self.rows = Gio.ListStore(item_type=RowItem)
        rfactory = Gtk.SignalListItemFactory()
        rfactory.connect("setup", lambda _f, item: self.setup_row(item, MosaicRow(self)))
        rfactory.connect("bind", lambda _f, item: item.get_child().set_row(item.get_item()))
        rfactory.connect("unbind", lambda _f, item: item.get_child().clear())
        self.mosaic = Gtk.ListView(model=Gtk.NoSelection(model=self.rows), factory=rfactory,
                                   css_classes=["mosaic"])
        self.mosaic_scroll = Gtk.ScrolledWindow(child=self.mosaic, vexpand=True,
                                                hscrollbar_policy=Gtk.PolicyType.NEVER,
                                                css_classes=["mosaic-scroll"])
        # Photo size (mosaic.py): Ctrl+scroll and pinch; the zoom shortcuts are in chrome.py.
        self.mosaic_size_save_id = 0
        self.mosaic_size_relayout_id = 0
        self.hover_back_id = 0             # hover zoom back after resizing (mosaic.py)
        self.mosaic_size_anchor = None     # photo kept at the top while resizing (None: take one)
        self.mosaic_wheel_acc = 0.0
        self.mosaic_pinch_base = None
        mwheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL,
                                           propagation_phase=Gtk.PropagationPhase.CAPTURE)
        mwheel.connect("scroll", self.on_mosaic_wheel)
        mwheel.connect("scroll-end", lambda *_a: setattr(self, "mosaic_wheel_acc", 0.0))
        self.mosaic_scroll.add_controller(mwheel)
        mpinch = Gtk.GestureZoom()
        mpinch.connect("begin", self.on_mosaic_pinch_begin)
        mpinch.connect("scale-changed", self.on_mosaic_pinch)
        mpinch.connect("end", self.on_mosaic_pinch_end)
        mpinch.connect("cancel", self.on_mosaic_pinch_end)
        self.mosaic_scroll.add_controller(mpinch)
        self.mosaic_spinner = Adw.Spinner(width_request=32, height_request=32,
                                          halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.mosaic_stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.mosaic_stack.add_named(self.mosaic_spinner, "loading")
        # The current section's heading, pinned to the top while its photos scroll
        # under it (mosaic.py update_sticky). Built like a heading row, so the two
        # line up exactly at the handover.
        self.sticky = Gtk.Box(css_classes=["sticky-header"], can_target=False, visible=False)
        heading = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.END,
                          hexpand=True, css_classes=["mosaic-header"])
        self.sticky_label = StickyTitle()
        heading.append(self.sticky_label)
        heading.append(Gtk.Separator())
        self.sticky.append(heading)
        mosaic_overlay = StickyOverlay(self.mosaic_scroll, self.sticky)
        mosaic_overlay.connect("get-child-position", self.place_sticky)
        self.mosaic_overlay = mosaic_overlay
        self.mosaic_scroll.get_vadjustment().connect("value-changed",
                                                     lambda *_: self.update_sticky())
        self.zoom_hold = None      # a sidebar slide zooming the mosaic (mosaic.py)
        self.mosaic_scroll.get_vadjustment().connect("changed", self.keep_zoom_pivot)
        self.rows.connect("items-changed", lambda *_: self.update_sticky())
        self.mosaic_stack.add_named(mosaic_overlay, "rows")

        welcome_btn = Gtk.Button(label="Add Folder", halign=Gtk.Align.CENTER,
                                 css_classes=["pill", "suggested-action"])
        welcome_btn.connect("clicked", lambda *_: self.add_roots())
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.connect("notify::visible-child-name", lambda *_a: self.update_rotate_btn())
        self.stack.add_named(Adw.StatusPage(icon_name=APP_ID, title=APP_NAME,
                                            description="Add a folder of photos to start.",
                                            child=welcome_btn), "welcome")
        self.empty_page = Adw.StatusPage(icon_name="image-x-generic-symbolic", title="No Photos",
                                         description="This folder has no photos.")
        self.stack.add_named(self.empty_page, "empty")
        self.stack.add_named(photo, "photo")
        self.stack.add_named(self.mosaic_stack, "mosaic")

        # Feed: one column, each photo full width.
        self.feed_store = Gio.ListStore(item_type=Gtk.StringObject)
        ffactory = Gtk.SignalListItemFactory()
        ffactory.connect("setup", lambda _f, item: self.setup_row(item, FeedItem(self)))
        ffactory.connect("bind", lambda _f, item:
                         item.get_child().set_item(item.get_item().get_string()))
        ffactory.connect("unbind", lambda _f, item: item.get_child().clear())
        self.feed = Gtk.ListView(model=Gtk.NoSelection(model=self.feed_store), factory=ffactory,
                                 css_classes=["feed"])
        self.feed_scroll = Gtk.ScrolledWindow(child=self.feed, vexpand=True,
                                              hscrollbar_policy=Gtk.PolicyType.AUTOMATIC)
        self.feed.get_vadjustment().connect("value-changed", self.on_feed_scrolled)
        fmotion = Gtk.EventControllerMotion()
        fmotion.connect("motion", lambda _c, x, y: setattr(self, "feed_pointer", (x, y)))
        fmotion.connect("leave", lambda _c: setattr(self, "feed_pointer", None))
        self.feed_scroll.add_controller(fmotion)
        fscroll = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL,
                                            propagation_phase=Gtk.PropagationPhase.CAPTURE)
        fscroll.connect("scroll", self.on_feed_wheel)
        fscroll.connect("scroll-begin", self.on_feed_scroll_begin)
        self.feed_scroll.add_controller(fscroll)
        fpinch = Gtk.GestureZoom()
        fpinch.connect("begin", self.on_feed_pinch_begin)
        fpinch.connect("scale-changed", self.on_feed_pinch)
        fpinch.connect("end", lambda *_a: setattr(self, "feed_pinching", False))
        fpinch.connect("cancel", lambda *_a: setattr(self, "feed_pinching", False))
        self.feed_scroll.add_controller(fpinch)
        self.feed_pinching = False
        self.feed_scroll_began = None   # (time, v, h) when a touchpad scroll started
        self.feed_pinch_wait = 0        # frames before a pinch may zoom (see feed.py)
        self.feed_pinch_pending = None  # (scale, center) held back meanwhile
        self.feed_layout_id = 0         # holds the zoomed spot during layout (feed.py)
        self.feed_layout_clock = None
        self.feed_layout_frame = -1     # the frame it last nudged the scroll in
        self.stack.add_named(self.feed_scroll, "feed")
        # The folder view: every folder as a strip of its photos, in the widened
        # sidebar (overview.py).
        self.build_overview()

        self.main_view = Adw.ToolbarView(content=self.stack)
        self.main_view.add_top_bar(header)

    def run_frames(self, widget, attr, step):
        """Call step() on each of widget's frames until it returns False. A frame
        callback left running keeps the window redrawing and using CPU, so it
        stops as soon as there is nothing to do. `attr` holds the callback's id
        (0: not running), so only one runs at a time."""
        if getattr(self, attr):
            return

        def tick(_widget, _clock):
            more = False
            try:
                more = step()
            finally:
                if not more:             # also when step() raised: let it wake again
                    setattr(self, attr, 0)
            return GLib.SOURCE_CONTINUE if more else GLib.SOURCE_REMOVE
        setattr(self, attr, widget.add_tick_callback(tick))

    def wake_strip(self):
        self.run_frames(self.strip, "strip_tick_id", self.on_strip_frame)

    def wake_mosaic(self):
        self.run_frames(self.mosaic_scroll, "mosaic_tick_id", self.on_mosaic_frame)

    def wake_feed(self):
        self.run_frames(self.feed, "feed_tick_id", self.on_feed_frame)

    @staticmethod
    def setup_row(item, child):
        # Rows can't take focus or be activated: otherwise a click focuses the
        # row and the list scrolls to show it, jumping on tall photos.
        item.set_focusable(False)
        item.set_activatable(False)
        item.set_child(child)

    # ----- the buttons and panels over the headers -----

    def place_overlay(self, overlay, child, rect):
        """Place the sidebar button, folder picker, main menu, layout switch and
        the folder view's panels. All follow the sliding (and widening) sidebar
        and move with the headers (fullscreen hide/show)."""
        natural = child.get_preferred_size()[1]
        w, h = natural.width, natural.height
        rect.width, rect.height = w, h
        # The headers were laid out earlier in this same pass: read where they are now.
        ok, hb = self.heading.get_ancestor(Adw.HeaderBar).compute_bounds(self.main_view)
        self.header_y = hb.get_y() if ok else 0
        head_h = round(hb.get_height()) if ok else 46
        # The split view was allocated earlier in this pass: this is where the
        # sidebar is now, mid-slide included.
        side_x, edge = None, 0
        if self.sidebar_view.get_mapped():
            ok, side = self.sidebar_view.compute_bounds(overlay)
            if ok and side.get_width() > 0:
                side_x = side.get_x()
                edge = max(0, side_x + side.get_width())
        # The folder view widens the sidebar: its right edge runs from the
        # sidebar's own edge (wide 0) to the window's (wide 1).
        full = edge + self.wide * (overlay.get_width() - edge)
        # In the header row it stops short of the window's close button.
        right = edge + self.wide * (self.controls_x(overlay) - edge)
        if child is self.wide_head:          # covers the main header's buttons
            rect.x, rect.y = round(edge), round(self.header_y)
            rect.width, rect.height = max(0, round(right) - round(edge)), head_h
            return True
        if child is self.wide_fill:          # the widened part below the header
            rect.x, rect.y = round(edge), round(self.header_y) + head_h
            rect.width = max(0, round(full) - round(edge))
            rect.height = max(0, overlay.get_height() - rect.y)
            return True
        if child is self.wide_body:          # the folder view, under the header
            rect.x, rect.y = 0, round(self.header_y) + head_h
            rect.width = round(full)
            rect.height = max(0, overlay.get_height() - rect.y)
            return True
        if child is self.menu_btn:
            # At the sidebar header's right end, following the widening edge; in
            # the folder view, left of the close button.
            if side_x is None and not self.wide:
                rect.x = -w - 20                 # sidebar closed: out of sight
            else:
                rect.x = round(right - w - 6 * (1 - self.wide))
            rect.y = (head_h - h) // 2 + round(self.header_y)
            return True
        if child is self.picker:             # centered in the (widened) sidebar
            left = side_x if side_x is not None else -full - w
            rect.x = round((left + full - w) / 2)
            rect.y = (head_h - h) // 2 + round(self.header_y)
            return True
        # The sidebar button stays at the window's top-left corner; the layout
        # switch sits right of it, or right of the sidebar when open.
        ham_w = self.hamburger_panel.get_preferred_size()[1].width or 48
        if child is self.hamburger_panel:
            rect.x, rect.y = 0, round(self.header_y)
            return True
        rect.x = round(max(edge + 6, ham_w + 4))
        rect.y = (46 - h) // 2 + round(self.header_y)
        # Reserve the widest case (sidebar closed) so the title never runs under
        # them; resized after this pass, and only when it changes.
        ok, sp = self.head_spacer.compute_bounds(self.heading.get_ancestor(Adw.HeaderBar))
        need = max(0, ham_w + 4 + w + 6 - (round(sp.get_x()) if ok else 0))
        if need != self.head_spacer.get_size_request()[0]:
            GLib.idle_add(lambda: self.head_spacer.set_size_request(need, -1) or False)
        return True

    def controls_x(self, overlay):
        """Where the main header's window buttons (close) start, else the window's
        right edge."""
        controls = getattr(self, "end_controls", None)
        if controls is None:
            header = self.heading.get_ancestor(Adw.HeaderBar)
            stack = [header]
            while stack:
                widget = stack.pop()
                if (isinstance(widget, Gtk.WindowControls)
                        and widget.get_side() == Gtk.PackType.END):
                    controls = self.end_controls = widget
                    break
                child = widget.get_first_child()
                while child is not None:
                    stack.append(child)
                    child = child.get_next_sibling()
        if controls is not None and controls.get_visible() and not controls.get_empty():
            ok, b = controls.compute_bounds(overlay)
            if ok and b.get_width() > 0:
                return b.get_x() - 6
        return overlay.get_width()

    def toggle_sidebar(self):
        """The sidebar button, its shortcut and Esc cycle through: the view
        alone, the view with the sidebar, and the folder view (the sidebar
        widened). With the sidebar off (Settings), they switch between the view
        and the folder view."""
        if self.overview:
            self.leave_overview()
            self.split.set_show_sidebar(False)
        elif self.config["sidebar_off"] and self.config["roots"]:
            self.set_layout("folders")
        elif not self.split.get_show_sidebar():
            self.split.set_show_sidebar(True)
        elif self.config["roots"] and not self.config["folder_view_off"]:
            self.set_layout("folders")
        else:                                  # no folder view (none to show, or turned off)
            self.split.set_show_sidebar(False)

    def follow_header(self, _widget, _clock):
        """While the headers slide, re-place the overlaid buttons every frame
        (place_overlay reads the header's position in that same layout pass)."""
        self.overlay_root.queue_allocate()
        self.header_tick_frames = 0 if self.header_y != self.last_header_y else self.header_tick_frames + 1
        self.last_header_y = self.header_y
        if self.header_tick_frames > 5:          # still for 5 frames: done
            self.header_tick = 0
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def on_sidebar_toggled(self, *_):
        self.start_zoom()                  # the mosaic zooms as the sidebar slides
        if not self.split.get_show_sidebar() and self.overview:
            # Closed another way (narrow window, swipe): the folder view lives in
            # the sidebar, so it closes too.
            self.leave_overview()
        self.config["sidebar"] = self.split.get_show_sidebar()
        save_config(self.config)
