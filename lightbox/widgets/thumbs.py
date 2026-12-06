from gi.repository import Gtk

from ..constants import HEART_ICON, STRIP_PX
from ..media import is_video
from ..util import fmt_duration


class Thumb(Gtk.Picture):
    """A thumbnail cropped to fill its square."""

    def __init__(self, size):
        super().__init__(content_fit=Gtk.ContentFit.COVER, can_shrink=True, css_classes=["thumb"])
        self.path = None
        self.set_size_request(size, size)
        self.set_overflow(Gtk.Overflow.HIDDEN)


class FixedThumb(Thumb):
    """A thumbnail that is always exactly `size` square, whatever the image."""

    def __init__(self, size):
        super().__init__(size)
        self.size = size

    def do_measure(self, orientation, for_size):
        return self.size, self.size, -1, -1


class StripTile(Gtk.Overlay):
    """A photo/video thumbnail; videos get a ▶ badge with their length."""

    def __init__(self, size=STRIP_PX):
        super().__init__()
        self.path = None
        self.pic = Thumb(size)
        self.set_child(self.pic)
        self.badge = Gtk.Box(spacing=3, halign=Gtk.Align.START, valign=Gtk.Align.END,
                             css_classes=["video-badge"], visible=False)
        self.badge.append(Gtk.Image(icon_name="media-playback-start-symbolic", pixel_size=10))
        self.length = Gtk.Label(visible=False)
        self.badge.append(self.length)
        self.add_overlay(self.badge)
        self.heart = None              # favorite mark (mosaic / grid), made when first shown

    def set_favorite(self, on):
        """A small heart in the corner for a favorite photo."""
        if self.heart is None:
            if not on:
                return
            self.heart = Gtk.Image(icon_name=HEART_ICON, pixel_size=14, halign=Gtk.Align.END,
                                   valign=Gtk.Align.END, can_target=False,
                                   css_classes=["fav-badge"])
            self.add_overlay(self.heart)
        self.heart.set_visible(on)

    def fill(self, path, tex, duration):
        self.path = path
        self.pic.set_paintable(tex)
        self.badge.set_visible(bool(path) and is_video(path))
        self.set_duration(duration)

    def set_duration(self, duration):
        self.length.set_visible(bool(duration))
        if duration:
            self.length.set_label(fmt_duration(duration))
