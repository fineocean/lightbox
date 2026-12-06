from gi.repository import Gdk, GObject, Gtk, Pango

from ..constants import MOSAIC_GAP, MOSAIC_HEADER_PX
from ..layout import band_constants
from .thumbs import StripTile


class RowItem(GObject.Object):
    """One justified row: cells (one (path, aspect) photo each) sharing one
    height (see band_constants). With date sections, `label` is the row's
    section heading, shown by the pinned heading."""

    header = None

    def __init__(self, cells, last, fixed_ratio, label=None):
        super().__init__()
        self.cells, self.last, self.fixed_ratio = cells, last, fixed_ratio
        self.label = label
        self.k, self.c = band_constants(cells)
        self.paths = [p for cell in cells for p, _a in cell]

    def height_for(self, width):
        if self.fixed_ratio:                     # short last row: not stretched
            return width * self.fixed_ratio
        return (width - self.c) / self.k


class HeaderItem(RowItem):
    """The start of a date section: its heading and a line."""

    def __init__(self, label):
        super().__init__([], True, None, label=label)
        self.header = label

    def height_for(self, _width):
        return MOSAIC_HEADER_PX


class MosaicRow(Gtk.Widget):
    """One row's photos, uncropped. The height follows the width, so the mosaic
    scales smoothly while the sidebar slides."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.row = None
        self.tiles = []
        # A section's heading (shown instead of photos for a HeaderItem).
        self.heading = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.END,
                               css_classes=["mosaic-header"], visible=False)
        self.heading_label = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.heading.append(self.heading_label)
        self.heading.append(Gtk.Separator())
        self.heading.set_parent(self)

    def set_row(self, row):
        self.row = row
        self.heading.set_visible(row.header is not None)
        if row.header is not None:
            self.heading_label.set_label(row.header)
        while len(self.tiles) < len(row.paths):
            tile = StripTile(1)
            tile.add_css_class("mosaic-tile")
            tile.set_overflow(Gtk.Overflow.HIDDEN)   # keeps the hover zoom inside the tile
            tile.set_cursor_from_name("pointer")
            click = Gtk.GestureClick()
            click.connect("released", lambda *_a, t=tile: t.path and self.win.open_single(t.path))
            tile.add_controller(click)
            menu = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
            menu.connect("pressed", lambda g, _n, x, y, t=tile: t.path and self.win.on_media_menu(g, x, y, t))
            tile.add_controller(menu)
            tile.set_parent(self)
            self.tiles.append(tile)
        while len(self.tiles) > len(row.paths):
            tile = self.tiles.pop()
            self.win.unbind_tile(tile)
            tile.unparent()
        for tile, path in zip(self.tiles, row.paths):
            self.win.bind_tile(tile, path)
            tile.set_favorite(self.win.shows_heart(path))
        self.queue_resize()

    def clear(self):
        for tile in self.tiles:
            self.win.unbind_tile(tile)
        self.row = None

    def do_dispose(self):
        for tile in self.tiles:
            self.win.unbind_tile(tile)
            tile.unparent()
        self.tiles = []
        if self.heading is not None:
            self.heading.unparent()
            self.heading = None
        Gtk.Widget.do_dispose(self)

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.VERTICAL and self.row and for_size > 0:
            h = max(1, round(self.row.height_for(for_size)))
            return h, h, -1, -1
        return 0, 0, -1, -1

    def do_size_allocate(self, width, height, baseline):
        if not self.row:
            return
        self.win.check_mosaic_width()
        if self.row.header is not None:
            rect = Gdk.Rectangle()
            rect.x, rect.y, rect.width, rect.height = 0, 0, width, height
            self.heading.size_allocate(rect, -1)
            return
        # Widths come from the exact row height, not the allocated one (rounded
        # to whole pixels): from that, the rounding error times the row's width
        # in photos landed on its last tile, which jittered by several pixels
        # each frame while the sidebar slides.
        exact = self.row.height_for(width) or height
        x = 0.0
        cells = self.row.cells
        tiles = iter(self.tiles)
        for n, cell in enumerate(cells):
            if len(cell) == 1:
                w = cell[0][1] * exact
            else:
                w = (exact - MOSAIC_GAP * (len(cell) - 1)) / sum(1 / a for _p, a in cell)
            # Round exact edges, and let a full row's last cell absorb the rounding,
            # so neighbors meet exactly and the right edge is flush.
            x0 = round(x)
            x1 = width if (n == len(cells) - 1 and not self.row.last) else round(x + w)
            y = 0.0
            for m, (_p, a) in enumerate(cell):
                h = w / a if len(cell) > 1 else height
                y0 = round(y)
                y1 = height if m == len(cell) - 1 else round(y + h)
                rect = Gdk.Rectangle()
                rect.x, rect.y, rect.width, rect.height = x0, y0, max(1, x1 - x0), max(1, y1 - y0)
                next(tiles).size_allocate(rect, -1)
                y += h + MOSAIC_GAP
            x += w + MOSAIC_GAP
