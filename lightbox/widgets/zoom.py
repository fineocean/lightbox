from gi.repository import Gdk, Graphene, Gsk, Gtk

from ..constants import ZOOM_MAX


class ZoomView(Gtk.Widget):
    """Shows a Gtk.Picture fitted to the view, zoomable around the pointer
    (Ctrl+scroll, pinch, zoom shortcuts) and draggable once zoomed in."""

    def __init__(self, picture):
        super().__init__(hexpand=True, vexpand=True)
        self.picture = picture
        picture.set_content_fit(Gtk.ContentFit.FILL)
        picture.set_parent(self)
        self.set_overflow(Gtk.Overflow.HIDDEN)
        self.z = 1.0
        self.ox = self.oy = 0.0          # pan: image center offset from view center
        self.drag_from = (0.0, 0.0)      # the pan when the drag began
        self.pointer = None

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _c, x, y: setattr(self, "pointer", (x, y)))
        motion.connect("leave", lambda _c: setattr(self, "pointer", None))
        self.add_controller(motion)
        scroll = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.connect("scroll", self.on_scroll)
        self.add_controller(scroll)
        pinch = Gtk.GestureZoom()
        pinch.connect("begin", lambda _g, _s: setattr(self, "pinch_z", self.z))
        pinch.connect("scale-changed", self.on_pinch)
        self.add_controller(pinch)
        drag = Gtk.GestureDrag()
        drag.connect("drag-begin", self.on_drag_begin)
        drag.connect("drag-update", self.on_drag_update)
        drag.connect("drag-end", lambda *_a: self.update_cursor())
        self.add_controller(drag)

    def do_dispose(self):
        if self.picture is not None:
            self.picture.unparent()
            self.picture = None
        Gtk.Widget.do_dispose(self)

    # geometry

    def fitted(self):
        """Size of the image fitted inside the view at zoom 1."""
        w, h = self.get_width(), self.get_height()
        paintable = self.picture.get_paintable()
        ar = paintable.get_intrinsic_aspect_ratio() if paintable else 0
        if not ar or not w or not h:
            return w, h
        return (w, w / ar) if w / ar <= h else (h * ar, h)

    def placement(self):
        """Top-left and size of the zoomed image. Clamps the pan so the image
        leaves no gap at an edge it can fill."""
        w, h = self.get_width(), self.get_height()
        fw, fh = self.fitted()
        sw, sh = fw * self.z, fh * self.z
        self.ox = 0.0 if sw <= w else max((w - sw) / 2, min((sw - w) / 2, self.ox))
        self.oy = 0.0 if sh <= h else max((h - sh) / 2, min((sh - h) / 2, self.oy))
        return (w - sw) / 2 + self.ox, (h - sh) / 2 + self.oy, sw, sh

    def do_measure(self, orientation, for_size):
        return 0, 0, -1, -1

    def do_size_allocate(self, width, height, baseline):
        x, y, sw, sh = self.placement()
        t = Gsk.Transform.new().translate(Graphene.Point().init(round(x), round(y)))
        self.picture.allocate(max(1, round(sw)), max(1, round(sh)), -1, t)

    # zooming

    def reset(self):
        self.z, self.ox, self.oy = 1.0, 0.0, 0.0
        self.update_cursor()
        self.queue_allocate()

    def zoom_to(self, z, at=None):
        """Zoom to `z`, keeping the image point under `at` (default: the
        pointer, else the center) in place."""
        z = max(1.0, min(ZOOM_MAX, z))
        if z == self.z:
            return
        px, py = at or self.pointer or (self.get_width() / 2, self.get_height() / 2)
        x, y, sw, sh = self.placement()
        u, v = (px - x) / sw, (py - y) / sh            # the image point under the pointer...
        self.z = z
        fw, fh = self.fitted()
        sw, sh = fw * z, fh * z
        w, h = self.get_width(), self.get_height()
        self.ox = px - u * sw - (w - sw) / 2           # ...stays under the pointer
        self.oy = py - v * sh - (h - sh) / 2
        self.update_cursor()
        self.queue_allocate()

    def zoom_by(self, factor):
        self.zoom_to(self.z * factor)

    def on_scroll(self, ctl, _dx, dy):
        if not ctl.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK:
            return False
        self.zoom_by(1.15 ** -dy)
        return True

    def on_pinch(self, gesture, scale):
        ok, cx, cy = gesture.get_bounding_box_center()
        self.zoom_to(self.pinch_z * scale, (cx, cy) if ok else None)

    # panning

    def on_drag_begin(self, gesture, _x, _y):
        if self.z <= 1.0:
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return
        self.drag_from = (self.ox, self.oy)
        self.set_cursor_from_name("grabbing")

    def on_drag_update(self, _gesture, dx, dy):
        if self.z > 1.0:
            self.ox, self.oy = self.drag_from[0] + dx, self.drag_from[1] + dy
            self.queue_allocate()

    def update_cursor(self):
        self.set_cursor_from_name("grab" if self.z > 1.0 else None)
