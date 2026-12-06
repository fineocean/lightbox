"""A folder in the folder view: a 3:1 strip of its photos (one wide photo, or
mostly three side by side, sometimes two or one), its name in the corner.

Hovering zooms the photos in slightly and slowly crossfades through the
folder; leaving keeps the photos it reached. Hovering the bottom band shows
the description across the full width. Photos and grouping are shuffled on
every launch. With Settings > Use Folder Covers, a strip shows only the
folder's cover (as in the sidebar), and hovering only zooms."""

import random

from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk, Pango

from ..constants import DESCRIPTION_MAX, TITLE_MAX
from ..media import is_video, load_thumb, media_size, turned
from ..util import basename
from .sidebar import InlineEdit

RATIO = 3.0              # long side : short side (width : height; height : width when tall)
TALL_TEXT_PX = 76        # under a tall cover: the name and two lines of description
WIDE = 2.2               # a photo this wide fills the strip on its own
RADIUS = 10
MAX_PHOTOS = 40          # looked at per folder
SET_SIZES = ((3, 0.6), (2, 0.25), (1, 0.15))   # photos side by side, and how often
FIRST_CHANGE_MS = 700    # after the pointer arrives
CHANGE_EVERY_MS = 2600
FADE_S = 1.2
ZOOM = 1.06              # hover zoom, as in the mosaic
ZOOM_S = 0.22


def _now():
    return GLib.get_monotonic_time() / 1e6


def _ease(t):
    return t * t * (3 - 2 * t)


def _ease_out(t):
    return 1 - (1 - t) ** 3


def _cell_aspect(a, count):
    """A photo's cell width (height 1) in a set of `count`: cropped to at most
    its share of the strip (a third, a half, or all of it)."""
    return min(a, RATIO / count)


def make_sets(aspects):
    """Group photo indexes into sets that each fill a strip, shuffled: a wide
    photo alone, else mostly three, sometimes two or one."""
    sizes, weights = zip(*SET_SIZES)
    order = list(range(len(aspects)))
    random.shuffle(order)
    sets, i, n = [], 0, len(order)
    while i < n:
        if aspects[order[i]] >= WIDE:
            sets.append([order[i]])
            i += 1
            continue
        want = random.choices(sizes, weights)[0]
        group = []
        while i < n and len(group) < want and aspects[order[i]] < WIDE:
            group.append(order[i])
            i += 1
        sets.append(group)
    return sets


class FolderStrip(Gtk.Widget, InlineEdit):
    def __init__(self, win, path, title, description, pinned=False, tall=False):
        """`tall`: the folder view's single-row layout (Settings): a 1:3 cover
        as tall as the view allows, photos stacked down it, and the name and
        description under it rather than over it."""
        super().__init__(hexpand=not tall, cursor=Gdk.Cursor.new_from_name("pointer"),
                         overflow=Gtk.Overflow.HIDDEN,
                         css_classes=["folder-strip"] + (["tall"] if tall else []))
        self.win, self.path, self.tall = win, path, tall
        self.alive = True
        self.paths, self.aspects, self.sets = [], [], []
        self.texs = {}                 # photo index -> texture (None: couldn't load)
        self.loading = set()           # photo indexes being loaded
        self.shown, self.prev, self.fade_start = 0, None, 0.0   # set indexes; prev fades out
        self.waiting = None            # set to fade to once its photos are in
        self.zoom_from, self.zoom_to, self.zoom_start = 1.0, 1.0, 0.0
        self.tick_id = 0
        self.timer = 0

        # The name in the corner. Hovering anywhere along the bottom band reveals
        # the description, so the pointer can rest off the text while reading.
        self.label = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                             valign=Gtk.Align.START if tall else Gtk.Align.END,
                             css_classes=["strip-label"])
        if tall:                       # under the cover: from its left edge
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_start=2,
                            margin_end=2, margin_top=10, valign=Gtk.Align.START)
        else:
            inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_start=16,
                            margin_end=16, margin_top=18, margin_bottom=12)
        self.name = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, css_classes=["strip-name"])
        inner.append(self.name)
        # Right-click > Rename… / Edit Description… turns a line into a field.
        inner.append(self.make_editor("name", basename(path), "strip-name-edit", TITLE_MAX))
        self.detail = Gtk.Label(xalign=0, wrap=True, lines=2, wrap_mode=Pango.WrapMode.WORD_CHAR,
                                ellipsize=Pango.EllipsizeMode.END, css_classes=["strip-detail"])
        self.reveal = Gtk.Revealer(child=self.detail, transition_duration=220,
                                   transition_type=Gtk.RevealerTransitionType.SLIDE_UP)
        inner.append(self.reveal)
        inner.append(self.make_editor("detail", "Add a description", "strip-detail-edit",
                                      DESCRIPTION_MAX))
        self.label.append(inner)
        self.band = Gtk.EventControllerMotion()
        self.band.connect("enter", lambda *_a: self.show_detail(True))
        self.band.connect("leave", lambda *_a: self.show_detail(False))
        self.label.add_controller(self.band)
        self.label.set_parent(self)
        self.set_texts(title, description)
        # Pinned folders: a small pin in the top-right corner, as in the sidebar.
        self.pin = None
        if pinned:
            self.pin = Gtk.Image(icon_name="view-pin-symbolic", pixel_size=14,
                                 css_classes=["strip-pin"], can_target=False)
            self.pin.set_parent(self)

        self.motion = Gtk.EventControllerMotion()
        self.motion.connect("enter", lambda *_a: self.on_hover(True))
        self.motion.connect("leave", lambda *_a: self.on_hover(False))
        self.add_controller(self.motion)
        click = Gtk.GestureClick()
        click.connect("released", lambda *_a: self.on_click())
        self.add_controller(click)
        menu = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        menu.connect("pressed", lambda g, _n, x, y: self.win.on_strip_menu(g, x, y, self))
        self.add_controller(menu)
        # Shown again under a still pointer (no new "enter"): resume hovering.
        self.connect("map", lambda *_a: self.motion.contains_pointer() and self.on_hover(True))
        # Photos load on the folder view's own pool, only while it shows: closing
        # it (or rebuilding the strips) drops queued work; resume() requeues it.
        self.scanned = self.scanning = False
        self.resume()

    def retire(self):
        """Replaced by a new strip: stop, and drop queued work."""
        self.alive = False
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0

    def busy(self):
        """(Worker.) Is this strip's work still wanted?"""
        return self.alive and self.win.overview

    def resume(self):
        """Queue whatever was dropped while the folder view was closed."""
        if self.win.finished:              # quitting: the pool is shut down
            return
        if not self.scanned and not self.scanning:
            self.scanning = True
            self.win.overview_pool.submit(self._scan)
        elif self.sets:
            self.want(self.shown)

    def set_texts(self, title, description):
        self.name.set_label(title)
        self.detail.set_label(description or "")
        self.has_detail = bool(description)
        if self.tall or not self.has_detail:
            self.show_detail(False)

    def on_click(self):
        """Open the folder. While a line is being edited, a click on the strip
        saves the edit instead."""
        if self.editing is not None:
            self.finish_edit(True)
        else:
            self.win.open_from_overview(self.path)

    def edit_started(self, line):
        if line == "detail":
            self.reveal.set_visible(False)       # its field stands in for it
        self.show_detail(True)                   # the shade behind the text, for the field

    def edit_ended(self, line):
        self.name.set_visible(True)
        self.detail.set_visible(True)
        self.reveal.set_visible(True)
        self.show_detail(self.band.contains_pointer())

    def show_detail(self, on):
        if self.tall:                  # under the cover: the description always shows
            self.reveal.set_reveal_child(self.has_detail)
            return
        if self.editing is not None:   # editing over the strip: keep the shade
            self.label.add_css_class("open")
            return
        on = on and self.has_detail
        self.reveal.set_reveal_child(on)
        (self.label.add_css_class if on else self.label.remove_css_class)("open")

    def do_dispose(self):
        self.alive = False
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        if self.label is not None:
            self.label.unparent()
            self.label = None
        if self.pin is not None:
            self.pin.unparent()
            self.pin = None
        Gtk.Widget.do_dispose(self)

    # ----- photos: their shapes, and loading only what shows now or next -----

    def _scan(self):
        """(Worker.) The folder's photos and their shapes."""
        try:
            found = self._scan_shapes()
        except Exception:
            found = None                 # like a dropped scan: tried again on reopen
        GLib.idle_add(self._scanned, *(found or (None, None)))

    def _scan_shapes(self):
        """(Worker.) (paths, aspects), or None if no longer wanted."""
        if not self.busy():
            return None
        cover = self.win.folder_covers.get(self.path)
        if self.win.config["strip_covers"] and cover:
            paths = [cover]                      # Settings: the cover alone, never changing
        else:
            paths = self.win.folder_media(self.path)[:MAX_PHOTOS]
        aspects = []
        for p in paths:
            if not self.busy():
                return None
            known = self.win.media_size_of(p)
            if known:
                a = known[0] / known[1]
            elif is_video(p):
                a = 16 / 9                       # measuring would need ffprobe
            else:
                try:
                    size = media_size(p)
                except Exception:
                    size = None
                if size:
                    size = turned(size, self.win.turn_of(p))
                a = size[0] / size[1] if size and size[1] else 1.5
            aspects.append(min(max(a, 0.2), 5.0))
        return paths, aspects

    def _scanned(self, paths, aspects):
        self.scanning = False
        if self.win.finished:
            return False
        if paths is None:                  # dropped (see resume)
            return False
        self.scanned = True
        if self.alive:
            self.paths, self.aspects = paths, aspects
            self.sets = self.group()
            if self.sets:
                self.want(0)
        return False

    def long_aspects(self):
        """Each photo's length along the strip's long side, its short side 1:
        width / height, or height / width in a tall cover."""
        return [1 / a for a in self.aspects] if self.tall else self.aspects

    def group(self):
        return make_sets(self.long_aspects())

    def reshape(self, path, aspect):
        """A photo's shape turned (thumbs.py): regroup the sets with it."""
        if path not in self.paths:
            return
        self.aspects[self.paths.index(path)] = min(max(aspect, 0.2), 5.0)
        self.sets = self.group()
        self.shown, self.prev = min(self.shown, len(self.sets) - 1), None
        if self.sets:
            self.want(self.shown)
        self.queue_draw()

    def want(self, index):
        """Start loading set `index`'s photos."""
        if self.win.finished:              # quitting: the pool is shut down
            return
        for k in self.sets[index]:
            if k in self.texs or k in self.loading:
                continue
            tex = self.win.thumbs.get(self.paths[k])        # already in memory
            if tex is not None:
                self.texs[k] = tex
                continue
            self.loading.add(k)
            path = self.paths[k]
            self.win.overview_pool.submit(self._load, k, path, self.win.turn_of(path))
        self.queue_draw()

    def retexture(self, path):
        """The photo was turned (rotate): show its turned thumbnail."""
        if path not in self.paths:
            return
        k = self.paths.index(path)
        self.texs.pop(k, None)
        if self.sets:
            self.want(self.shown)
        self.queue_draw()

    def _load(self, k, path, turn):
        if not self.busy():
            GLib.idle_add(self._dropped, k)
            return
        try:
            tex, _dur = load_thumb(path, turn)
        except Exception:
            tex = None
        GLib.idle_add(self._loaded, k, path, tex, turn)

    def _loaded(self, k, path, tex, turn):
        if not self.alive or self.win.finished:
            return False
        self.loading.discard(k)
        if turn != self.win.turn_of(path):    # turned while it loaded
            if self.sets:
                self.want(self.shown)
            return False
        self.texs[k] = tex
        if tex is not None:
            self.win.thumbs.put(path, tex)
        if self.waiting is not None and self.ready(self.waiting):
            index, self.waiting = self.waiting, None
            self.fade_to(index)
        self.queue_draw()
        return False

    def _dropped(self, k):
        self.loading.discard(k)            # want() asks for it again
        return False

    def ready(self, index):
        return all(k in self.texs for k in self.sets[index])

    def trim(self):
        """Keep only the photos showing now and the next ones."""
        keep = set(self.sets[self.shown]) | set(self.sets[(self.shown + 1) % len(self.sets)])
        for k in [k for k in self.texs if k not in keep]:
            del self.texs[k]

    # ----- hover: zoom in, slowly change -----

    def on_hover(self, on):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        self.zoom_from, self.zoom_to, self.zoom_start = self.zoom(), ZOOM if on else 1.0, _now()
        self.run()
        if on and len(self.sets) > 1:
            self.want((self.shown + 1) % len(self.sets))   # ready before it's needed
            self.timer = GLib.timeout_add(FIRST_CHANGE_MS, self.next_set)

    def next_set(self):
        self.timer = 0
        if not self.get_mapped() or len(self.sets) < 2:
            return GLib.SOURCE_REMOVE
        nxt = (self.shown + 1) % len(self.sets)
        if self.ready(nxt):
            self.fade_to(nxt)
        else:
            self.waiting = nxt
            self.want(nxt)
        self.want((nxt + 1) % len(self.sets))
        self.timer = GLib.timeout_add(CHANGE_EVERY_MS, self.next_set)
        return GLib.SOURCE_REMOVE

    def fade_to(self, index):
        if index == self.shown:
            return
        self.prev, self.shown, self.fade_start = self.shown, index, _now()
        self.run()

    def fade(self):
        return 1.0 if self.prev is None else min(1.0, (_now() - self.fade_start) / FADE_S)

    def zoom(self):
        t = min(1.0, (_now() - self.zoom_start) / ZOOM_S)
        return self.zoom_from + (self.zoom_to - self.zoom_from) * _ease_out(t)

    def run(self):
        if not self.tick_id:
            self.tick_id = self.add_tick_callback(self.on_tick)

    def on_tick(self, *_a):
        self.queue_draw()
        if self.fade() >= 1.0 and _now() - self.zoom_start >= ZOOM_S:
            if self.prev is not None:
                self.prev = None
                self.trim()
            self.tick_id = 0
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    # ----- size: always 3:1 -----

    def do_get_request_mode(self):
        return (Gtk.SizeRequestMode.CONSTANT_SIZE if self.tall
                else Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH)

    def cover_height(self, height):
        """A tall cover's height in a widget `height` tall: the rest holds the text."""
        return max(1, height - TALL_TEXT_PX)

    def do_measure(self, orientation, for_size):
        if self.tall:
            # As tall as the folder view allows (overview.py sets tall_px as it
            # resizes), and as wide as 1:3 makes the cover.
            h = self.win.tall_px
            if orientation == Gtk.Orientation.VERTICAL:
                return h, h, -1, -1
            w = round(self.cover_height(h) / RATIO)
            return w, w, -1, -1
        if orientation == Gtk.Orientation.HORIZONTAL:
            return 300, 390, -1, -1
        w = for_size if for_size > 0 else 390
        h = round(w / RATIO)
        return h, h, -1, -1

    def do_size_allocate(self, width, height, _baseline):
        r = Gdk.Rectangle()
        if self.tall:                  # the text under the cover
            top = self.cover_height(height)
            r.x, r.y, r.width, r.height = 0, top, width, height - top
        else:                          # the text over the strip's bottom
            r.x, r.y, r.width, r.height = 0, 0, width, height
        self.label.size_allocate(r, -1)
        if self.pin is not None:
            size = self.pin.get_preferred_size()[1]
            p = Gdk.Rectangle()
            p.width, p.height = size.width, size.height
            p.x, p.y = width - size.width - 10, 10
            self.pin.size_allocate(p, -1)

    # ----- drawing -----

    def draw_set(self, snapshot, index, W, H):
        group = self.sets[index] if index < len(self.sets) else []
        if not group:
            return
        longs = self.long_aspects()
        cells = [_cell_aspect(longs[k], len(group)) for k in group]
        total = sum(cells)
        length = H if self.tall else W           # cells run down a tall cover, else across
        pos = 0.0
        for n, k in enumerate(group):
            # Cells meet edge to edge; the last one takes up any rounding.
            size = length - pos if n == len(group) - 1 else round(length * cells[n] / total)
            x, y, cw, ch = (0, pos, W, size) if self.tall else (pos, 0, size, H)
            cell = Graphene.Rect().init(x, y, cw, ch)
            tex = self.texs.get(k)
            if tex is not None:
                # Cover the cell, centered, cropping whatever overflows.
                a = tex.get_width() / tex.get_height()
                tw, th = (cw, cw / a) if cw / a >= ch else (ch * a, ch)
                snapshot.push_clip(cell)
                snapshot.append_texture(tex, Graphene.Rect().init(
                    x + (cw - tw) / 2, y + (ch - th) / 2, tw, th))
                snapshot.pop()
            pos += size

    def do_snapshot(self, snapshot):
        W, H = self.get_width(), self.get_height()
        if self.tall:
            H = self.cover_height(H)               # the photos; the text is under them
        bounds = Graphene.Rect().init(0, 0, W, H)
        rounded = Gsk.RoundedRect()
        rounded.init_from_rect(bounds, RADIUS)     # in place: its return value is a broken copy
        snapshot.push_rounded_clip(rounded)
        snapshot.append_color(Gdk.RGBA(red=0.06, green=0.06, blue=0.06, alpha=1), bounds)
        # Hover zoom, around the center.
        z = self.zoom()
        snapshot.save()
        snapshot.translate(Graphene.Point().init(W / 2, H / 2))
        snapshot.scale(z, z)
        snapshot.translate(Graphene.Point().init(-W / 2, -H / 2))
        if self.prev is not None:
            self.draw_set(snapshot, self.prev, W, H)
            snapshot.push_opacity(_ease(self.fade()))
            self.draw_set(snapshot, self.shown, W, H)
            snapshot.pop()
        else:
            self.draw_set(snapshot, self.shown, W, H)
        snapshot.restore()
        if not self.tall:
            # A soft shade along the bottom keeps the name readable.
            shade = Graphene.Rect().init(0, H * 0.4, W, H * 0.6)
            stops = [Gsk.ColorStop(), Gsk.ColorStop()]
            stops[0].offset, stops[0].color = 0.0, Gdk.RGBA(red=0, green=0, blue=0, alpha=0)
            stops[1].offset, stops[1].color = 1.0, Gdk.RGBA(red=0, green=0, blue=0, alpha=0.65)
            snapshot.append_linear_gradient(shade, Graphene.Point().init(0, H * 0.4),
                                            Graphene.Point().init(0, H), stops)
        snapshot.pop()
        self.snapshot_child(self.label, snapshot)
        if self.pin is not None:
            self.snapshot_child(self.pin, snapshot)
