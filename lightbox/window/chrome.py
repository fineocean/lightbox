"""Fullscreen (headers and strip tuck away) and keyboard shortcuts."""

from gi.repository import Adw, Gdk, Gtk

from .. import keys
from ..constants import PLAYBACK
from ..media import is_video


class ChromeMixin:
    # ----- fullscreen -----

    def toggle_fullscreen(self):
        if self.is_fullscreen():
            self.unfullscreen()
        else:
            self.fullscreen()

    def on_fullscreen_changed(self, *_):
        # Fullscreen starts with the headers and the strip (with arrows) hidden;
        # they slide in from the top / bottom edge on demand.
        fs = self.is_fullscreen()
        self.set_headers(not fs)
        self.set_strip(not fs)

    def set_strip(self, show):
        if show != self.strip_reveal.get_reveal_child():
            self.strip_reveal.set_reveal_child(show)
        self.update_arrows()

    def update_arrows(self):
        """‹ › show where there is a photo to go to; in fullscreen only with the strip."""
        i, n = self.index, len(self.images)
        chrome = not self.is_fullscreen() or self.strip_reveal.get_reveal_child()
        self.prev_btn.set_visible(chrome and i > 0)
        self.next_btn.set_visible(chrome and 0 <= i < n - 1)

    def set_headers(self, show):
        if show == self.headers_shown:
            return
        self.headers_shown = show
        for view in (self.main_view, self.sidebar_view):
            view.set_reveal_top_bars(show)
        for widget in (self.hamburger_panel, self.layout_switch, self.picker, self.menu_btn):
            widget.set_can_target(show)
        self.header_tick_frames = 0
        if not self.header_tick:
            self.header_tick = self.main_view.add_tick_callback(self.follow_header)

    def on_window_motion(self, _ctl, _x, y):
        """Fullscreen: the top edge shows the headers; moving away (no menu
        open) hides them. The bottom edge does the same for the strip."""
        if not self.is_fullscreen():
            return
        if y <= 4:
            self.set_headers(True)
        elif y > 70 and self.headers_shown and not self.menu_open():
            self.set_headers(False)
        h =self.get_height()
        if self.layout == "single" and not self.overview and y >= h - 4:
            self.set_strip(True)
        elif y < h - self.strip_box.get_height() - 40 and self.strip_reveal.get_reveal_child():
            self.set_strip(False)

    # ----- keys -----

    def zoomable(self):
        """Do the zoom shortcuts work here? The feed, the mosaic / grid (photo
        size), or the single view showing a photo."""
        return (self.layout in ("feed", "mosaic") or
                (self.layout == "single" and self.stage_stack.get_visible_child_name() == "picture"))

    def zoom_step(self, factor):
        """Zoom by `factor`; None resets to fit."""
        if self.layout == "feed":
            self.set_feed_zoom(1.0 if factor is None else self.feed_zoom * factor)
        elif self.layout == "mosaic":
            self.mosaic_size_step(None if factor is None else (1 if factor > 1 else -1))
        elif factor is None:
            self.zoom.reset()
        else:
            self.zoom.zoom_by(factor)

    def on_key(self, _ctl, keyval, _code, state):
        focus = self.get_focus()
        if focus is not None and (isinstance(focus, Gtk.Editable)
                                  or focus.get_ancestor(Gtk.Popover) is not None
                                  or focus.get_ancestor(Adw.Dialog) is not None):
            # Typing in a field, or a menu / dialog is open: the keys are theirs.
            return False
        key, mods = keys.normalize(keyval, state)
        if (key, mods) == (Gdk.KEY_Escape, 0):            # fixed
            if self.is_fullscreen():
                self.unfullscreen()
            else:
                self.toggle_sidebar()
            return True
        action = keys.lookup(self.keymap, keyval, state)
        if action is not None:
            return self.run_key(action)
        # Fixed: Space (and Return in the no-playback build) in the single view.
        if (self.overview or self.layout != "single" or mods
                or key not in (Gdk.KEY_space, *(() if PLAYBACK else (Gdk.KEY_Return,)))):
            return False
        if self.current and is_video(self.current):
            self.toggle_play()           # no-playback build: opens the system's player
        elif key == Gdk.KEY_space:
            self.step(1)
        else:
            return False
        return True

    def run_key(self, action):
        """Do a shortcut's action (keys.py). False where it doesn't apply, so
        the key goes on (the mosaic and feed scroll with the arrows)."""
        if action == "fullscreen":
            self.toggle_fullscreen()
        elif action == "sidebar":
            self.toggle_sidebar()
        elif action == "view-single":
            self.set_layout("single")
        elif action == "view-mosaic":
            if self.layout == "mosaic" and not self.overview and self.images:
                # In the mosaic: switch between justified rows and square grid.
                self.set_mosaic_style("grid" if self.config["mosaic_style"] == "mosaic" else "mosaic")
            else:
                self.set_layout("mosaic")
        elif action == "view-feed":
            self.set_layout("feed")
        elif action == "refresh":
            self.refresh()
        elif action == "add-folder":
            self.add_roots()
        elif action == "settings":
            self.show_settings()
        elif action == "shortcuts":
            self.show_shortcuts()
        elif self.overview:
            return False          # the folder view scrolls with the keyboard
        elif action in ("zoom-in", "zoom-out", "zoom-reset"):
            if not self.zoomable():
                return False
            self.zoom_step({"zoom-in": 1.25, "zoom-out": 0.8}.get(action))
        elif self.layout != "single":
            return False          # the mosaic / feed scrolls with the keyboard
        elif action in ("rotate-right", "rotate-left"):
            if not self.can_rotate():
                return False
            self.rotate(90 if action == "rotate-right" else -90)
        elif action == "favorite":
            if not self.can_favorite():
                return False
            self.toggle_favorite()
        elif action == "mute":
            if not (self.current and is_video(self.current)):
                return False
            self.toggle_mute()
        elif action in ("previous", "next"):
            self.step(-1 if action == "previous" else 1)
        elif action in ("first", "last"):
            self.step((-1 if action == "first" else 1) * len(self.images))
        else:
            return False
        return True

    def keys_changed(self):
        """A key changed (Keyboard Shortcuts): use it, and show it in tooltips."""
        self.keymap = keys.keymap(self.config)
        h = lambda action: keys.hint(self.config, action)
        self.sidebar_btn.set_tooltip_text("Sidebar / Folders" + h("sidebar"))
        self.rotate_btn.set_tooltip_text("Rotate" + h("rotate-right"))
        self.layout_switch.get_toggle_by_name("single").set_tooltip("Single" + h("view-single"))
        self.layout_switch.get_toggle_by_name("feed").set_tooltip("Feed" + h("view-feed"))
        self.style_chips["mosaic"].set_tooltip_text("Mosaic" + h("view-mosaic"))
        self.style_chips["grid"].set_tooltip_text("Grid" + h("view-mosaic"))
        self.update_heart_btn()
