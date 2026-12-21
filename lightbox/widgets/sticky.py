from gi.repository import Graphene, Gtk, Pango


class StickyOverlay(Gtk.Overlay):
    """The mosaic's overlay for the pinned heading. The heading covers the
    scrolled window's scrollbar, so the scrollbar is drawn again over it,
    clipped to the heading (outside it the original shows as is)."""

    __gtype_name__ = "LightboxStickyOverlay"

    def __init__(self, scroll, sticky):
        super().__init__(child=scroll)
        self.scroll = scroll
        self.sticky = sticky
        self.add_overlay(sticky)
        self.bar = Gtk.WidgetPaintable(widget=scroll.get_vscrollbar())

    def do_snapshot(self, snapshot):
        Gtk.Overlay.do_snapshot(self, snapshot)
        bar = self.scroll.get_vscrollbar()
        if not (self.sticky.get_mapped() and bar.get_mapped()):
            return
        ok_s, s = self.sticky.compute_bounds(self)
        ok_b, b = bar.compute_bounds(self)
        if not (ok_s and ok_b):
            return
        clip = s.intersection(b)
        if not clip[0]:
            return
        snapshot.push_clip(clip[1])
        snapshot.save()
        snapshot.translate(Graphene.Point().init(b.get_x(), b.get_y()))
        self.bar.snapshot(snapshot, b.get_width(), b.get_height())
        snapshot.restore()
        snapshot.pop()


class StickyTitle(Gtk.Widget):
    """The pinned section heading's text. Styled like the heading rows' Gtk.Label
    (same CSS node name), but draws its own text, so changing it only redraws.
    The pinned heading changes text mid-layout while scrolling; a Gtk.Label
    would skip drawing for that frame and blink."""

    __gtype_name__ = "LightboxStickyTitle"

    def __init__(self):
        super().__init__(hexpand=True)
        self.text = ""
        self.quiet = False            # hide the text (place_sticky: fast pushes)

    def get_label(self):
        return self.text

    def set_quiet(self, quiet):
        if quiet != self.quiet:
            self.quiet = quiet
            self.queue_draw()

    def set_label(self, text):
        if text != self.text:
            self.text = text
            self.queue_draw()

    def _layout(self, text):
        layout = self.create_pango_layout(text)
        layout.set_ellipsize(Pango.EllipsizeMode.END)
        return layout

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.VERTICAL:
            h = self._layout("Ag").get_pixel_size()[1]   # one line, whatever it says
            return h, h, -1, -1
        return 0, 0, -1, -1

    def do_snapshot(self, snapshot):
        if not self.text or self.quiet:
            return
        layout = self._layout(self.text)
        layout.set_width(max(1, self.get_width()) * Pango.SCALE)
        snapshot.append_layout(layout, self.get_color())


StickyTitle.set_css_name("label")
