from gi.repository import Gtk, Pango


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
