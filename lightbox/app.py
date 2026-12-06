import os
import shutil
import sys

from gi.repository import Adw, Gdk, Gio, Gtk

from . import logs, media
from .constants import APP_ID, CACHE_DIR, CONFIG, DATA_NAME, LEGACY, LEGACY_CONFIG
from .window import LightboxWindow

STYLE = os.path.join(os.path.dirname(__file__), "style.css")


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.remove_data = False           # Settings > Remove All App Data: at shutdown

    def do_startup(self):
        Adw.Application.do_startup(self)
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        # Source checkout: use data/icons ahead of any installed copy (such as an
        # older Flatpak build's).
        icons = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "icons")
        if os.path.isdir(icons):
            theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
            theme.set_search_path([icons, *theme.get_search_path()])
        Gtk.Window.set_default_icon_name(APP_ID)
        css = Gtk.CssProvider()
        css.load_from_path(STYLE)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def do_activate(self):
        # The main window, focused or not (get_active_window() is None while the
        # app is unfocused, and could be some other window of ours).
        active = self.get_active_window()
        wins = [w for w in self.get_windows() if isinstance(w, LightboxWindow)]
        if isinstance(active, LightboxWindow):
            win = active
        else:
            win = wins[0] if wins else LightboxWindow(self)
        win.present()

    def do_shutdown(self):
        wins = [w for w in self.get_windows() if isinstance(w, LightboxWindow)]
        for win in wins:
            win.finish()                          # usually done already, on close
        media.stop_all()                          # kill ffmpeg instead of waiting for it
        if self.remove_data:
            # Let the workers finish first (ffmpeg is stopped, so it's quick):
            # a thumbnail or dates.json written after the delete would be left behind.
            for win in wins:
                for pool in (win.thumb_pool, win.full_pool, win.overview_pool, win.date_pool):
                    pool.shutdown(wait=True, cancel_futures=True)
            remove_app_data()
        Adw.Application.do_shutdown(self)


def remove_app_data():
    """Delete Lightbox's own folders: settings (folders, titles, descriptions,
    rotations, ...) and cache (thumbnails, sizes, dates). Never the photos."""
    for folder in (os.path.dirname(CONFIG), CACHE_DIR):
        if os.path.basename(folder) == DATA_NAME:   # only the app's own folder, never a parent
            shutil.rmtree(folder, ignore_errors=True)
    # Without a settings file, the next start would carry the old "Gallery"
    # settings over again (config.py). An empty one starts fresh instead.
    if LEGACY and os.path.exists(LEGACY_CONFIG):
        try:
            os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
            with open(CONFIG, "w") as f:
                f.write("{}")
        except OSError:
            pass


def main(argv=None):
    logs.install()
    return App().run(sys.argv if argv is None else argv)
