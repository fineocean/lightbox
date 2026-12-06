from gi.repository import Gdk, GLib, Gtk

from ..media import is_video
from .thumbs import StripTile


class FeedItem(Gtk.Widget):
    """One photo in the feed: full width, height from its proportions. Shows
    the thumbnail at once, then the sharp slices once decoded. Clicking a
    video opens it in the single view."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.path = None
        self.aspect = 1.0
        self.loaded_w = 0
        self.requested = 0
        self.slices = []                 # [(Gtk.Picture, source height)]
        self.tile = StripTile(1)         # thumbnail placeholder + video badge
        self.tile.add_css_class("feed-tile")
        self.tile.pic.set_content_fit(Gtk.ContentFit.FILL)
        self.tile.set_parent(self)
        click = Gtk.GestureClick()
        click.connect("released", lambda *_a: self.path and is_video(self.path)
                      and self.win.open_single(self.path))
        self.add_controller(click)

    def set_item(self, path):
        self.clear()
        self.path = path
        self.aspect = self.win.aspect(path)
        self.win.bind_tile(self.tile, path)
        self.win.feed_bound.setdefault(path, set()).add(self)
        self.queue_resize()

    def clear(self):
        if self.path is not None:
            items = self.win.feed_bound.get(self.path)
            if items is not None:
                items.discard(self)
                if not items:
                    del self.win.feed_bound[self.path]
        self.win.unbind_tile(self.tile)
        self.drop_slices()
        self.path = None
        self.requested = 0

    def drop_slices(self):
        for pic, _h in self.slices:
            pic.unparent()
        self.slices = []
        self.loaded_w = 0
        self.tile.pic.set_visible(True)

    def set_slices(self, path, width, slices):
        if path != self.path:
            return
        self.drop_slices()
        for tex, h in slices:
            pic = Gtk.Picture(paintable=tex, content_fit=Gtk.ContentFit.FILL, can_shrink=True,
                              can_target=False)
            pic.insert_before(self, self.tile)      # under the tile, so its badge stays on top
            self.slices.append((pic, h))
        self.loaded_w = width
        self.tile.pic.set_visible(False)
        self.queue_allocate()

    def do_dispose(self):
        self.clear()
        if self.tile is not None:
            self.tile.unparent()
            self.tile = None
        Gtk.Widget.do_dispose(self)

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def column(self, width):
        """Width the photo is drawn at: the row width, narrowed when zoomed out.
        Zoomed in, the rows themselves are wider than the view."""
        return width * min(1.0, self.win.feed_zoom)

    def do_measure(self, orientation, for_size):
        if not self.path:
            return 0, 0, -1, -1
        if orientation == Gtk.Orientation.HORIZONTAL:
            w = self.win.feed_row_width()             # wider than the view when zoomed in
            return w, w, -1, -1
        if for_size > 0:
            h = max(1, round(self.column(for_size) / self.aspect))
            return h, h, -1, -1
        return 0, 0, -1, -1

    def do_size_allocate(self, width, height, baseline):
        cw = round(self.column(width))
        x = (width - cw) // 2
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = x, 0, cw, height
        self.tile.size_allocate(rect, -1)
        total = sum(h for _p, h in self.slices)
        y = 0.0
        for n, (pic, h) in enumerate(self.slices):
            y0 = round(y)
            y1 = height if n == len(self.slices) - 1 else round(y + height * h / total)
            r = Gdk.Rectangle()
            r.x, r.y, r.width, r.height = x, y0, cw, max(1, y1 - y0)
            pic.size_allocate(r, -1)
            y += height * h / total
        if self.path and cw > 1:
            # Load at the on-screen pixel width; reload when it grows 15% or more.
            need = min(cw * self.get_scale_factor(), self.win.media_width(self.path) or 10 ** 6)
            if (not self.slices or need > self.loaded_w * 1.15) and need != self.requested:
                # Deferred: swapping in slices changes children, not allowed mid-allocation.
                self.requested = need
                GLib.idle_add(self.win.request_feed, self.path, need)   # returns None: runs once
