"""The main menu's dialogs: Settings, Keyboard Shortcuts and About."""

import platform
import threading
import time

import gi
from gi.repository import Adw, Gdk, GLib, Gtk

from .. import keys, media
from ..config import freeze, save_config
from ..constants import DATE_FORMATS
from .sorting import date_label
from ..constants import (ABOUT_TEXT, APP_ID, APP_NAME, COPYRIGHT, DEVELOPER, FFMPEG, IN_FLATPAK,
                         ISSUES_URL, LICENSE, PLAYBACK, RELEASE_NOTES, VERSION, WEBSITE)

class DialogsMixin:
    def show_shortcuts(self):
        """Keyboard Shortcuts (main menu, Ctrl+?): every shortcut; click one to
        change it."""
        view = Adw.ToolbarView(content=self._shortcuts_page())
        view.add_top_bar(Adw.HeaderBar())
        Adw.Dialog(title="Keyboard Shortcuts", child=view, content_width=640,
                   content_height=720).present(self)

    # ----- Keyboard Shortcuts -----

    def _shortcuts_page(self):
        """Every action with its keys. Clicking one asks for a key to add. A
        key used by another action moves to this one."""
        page = Adw.PreferencesPage()
        rows = {}

        def refresh():
            for action, (row, shown, reset) in rows.items():
                accels = keys.keys_of(self.config, action)
                shown.set_accelerator(" ".join(accels))
                shown.set_visible(bool(accels))
                row.set_subtitle("" if accels else "No shortcut")
                reset.set_visible(action in self.config["keys"])
            reset_all.set_sensitive(bool(self.config["keys"]))

        # At the top, beside the first heading, where it is seen without scrolling.
        reset_all = Gtk.Button(label="Reset All", valign=Gtk.Align.CENTER, css_classes=["flat"])
        reset_all.connect("clicked", lambda _b: (self.reset_keys(), refresh()))
        for n, (title, items) in enumerate(keys.ACTIONS):
            group = Adw.PreferencesGroup(title=title)
            if n == 0:
                group.set_description("Click a shortcut to add a key")
                group.set_header_suffix(reset_all)
            for action, what, _d in items:
                row = Adw.ActionRow(title=what, activatable=True)
                shown = Gtk.ShortcutLabel(valign=Gtk.Align.CENTER)
                reset = Gtk.Button(icon_name="edit-undo-symbolic", valign=Gtk.Align.CENTER,
                                   tooltip_text="Reset to Default", css_classes=["flat"])
                reset.connect("clicked", lambda _b, a=action: (self.set_keys(a, None), refresh()))
                row.add_suffix(shown)
                row.add_suffix(reset)
                row.connect("activated", lambda _r, a=action: self._ask_key(page, a, refresh))
                rows[action] = (row, shown, reset)
                group.add(row)
            page.add(group)
        fixed = Adw.PreferencesGroup(title="Fixed",
                                     description="These keys can't be changed.")
        for what, accel in keys.FIXED:
            row = Adw.ActionRow(title=what)
            row.add_suffix(Gtk.ShortcutLabel(accelerator=accel, valign=Gtk.Align.CENTER))
            fixed.add(row)
        page.add(fixed)
        refresh()
        return page

    def _ask_key(self, parent, action, done):
        """Wait for a key to add to `action`. Esc cancels; Backspace removes
        all its keys."""
        dialog = Adw.AlertDialog(
            heading=keys.NAMES[action],
            body="Press a key to add it.\nBackspace removes all keys. Esc cancels.")
        dialog.add_response("cancel", "Cancel")
        dialog.set_close_response("cancel")
        note = Gtk.Label(css_classes=["dim-label"], wrap=True, visible=False)
        dialog.set_extra_child(note)
        ctl = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)

        def pressed(_c, keyval, _code, state):
            key, mods = keys.normalize(keyval, state)
            if keyval in keys.MODIFIER_KEYS:
                return True                      # wait for the key itself
            if (key, mods) == (Gdk.KEY_Escape, 0):
                dialog.close()
            elif (key, mods) == (Gdk.KEY_BackSpace, 0):
                self.set_keys(action, [])
                dialog.close()
                done()
            elif (key, mods) in keys.RESERVED:
                note.set_label(f"{keys.label(keys.name_of(keyval, state))} is fixed and "
                               "can't be assigned.")
                note.set_visible(True)
            else:
                self.take_key(action, keys.name_of(keyval, state))
                dialog.close()
                done()
            return True
        ctl.connect("key-pressed", pressed)
        dialog.add_controller(ctl)
        dialog.present(parent)

    def take_key(self, action, accel):
        """Add `accel` to the keys of `action`, taking it from any other action.
        An action keeps at most MAX_KEYS keys: the oldest gives way."""
        wanted = keys.parse(accel)
        for other in keys.DEFAULTS:
            held = keys.keys_of(self.config, other)
            kept = [a for a in held if keys.parse(a) != wanted]
            if other != action and len(kept) != len(held):
                self.set_keys(other, kept, save=False)
        own = [a for a in keys.keys_of(self.config, action) if keys.parse(a) != wanted]
        self.set_keys(action, (own + [accel])[-keys.MAX_KEYS:])

    def set_keys(self, action, accels, save=True):
        """Give `action` these keys; None: back to its default keys."""
        if accels is None or list(accels) == list(keys.DEFAULTS[action]):
            self.config["keys"].pop(action, None)
        else:
            self.config["keys"][action] = list(accels)
        if save:
            save_config(self.config)
            self.keys_changed()

    def reset_keys(self):
        self.config["keys"].clear()
        save_config(self.config)
        self.keys_changed()

    def show_about(self):
        """The About dialog, from the details in constants.py."""
        about = Adw.AboutDialog(application_name=APP_NAME, version=VERSION,
                                application_icon=APP_ID, comments=ABOUT_TEXT,
                                release_notes_version=VERSION, release_notes=RELEASE_NOTES,
                                debug_info=debug_info(),
                                debug_info_filename=f"{APP_NAME.lower()}-debug-info.txt")
        for prop, value in (("developer-name", DEVELOPER), ("website", WEBSITE),
                            ("issue-url", ISSUES_URL), ("copyright", COPYRIGHT)):
            if value:
                about.set_property(prop, value)
        if DEVELOPER:
            about.add_credit_section("Code and design by", [DEVELOPER])
        if LICENSE is not None:
            about.set_license_type(LICENSE)
        about.present(self)

    def show_settings(self):
        """The Settings dialog. (Keyboard Shortcuts has its own dialog: show_shortcuts.)"""
        dialog = Adw.PreferencesDialog(title="Settings")
        page = Adw.PreferencesPage()
        for group in self._folder_groups():
            page.add(group)
        favorites = Adw.PreferencesGroup(title="Favorites")
        fav = Adw.SwitchRow(title="Enable Favorites", active=self.config["favorites_on"])
        fav.connect("notify::active", lambda r, _p: self.set_favorites_on(r.get_active()))
        favorites.add(fav)
        page.add(favorites)
        page.add(self._dates_group())
        group = Adw.PreferencesGroup(title="Storage")
        row = Adw.ActionRow(title="Thumbnail Cache", subtitle="Measuring…")
        clear = Gtk.Button(label="Clear", valign=Gtk.Align.CENTER,
                           css_classes=["destructive-action"], sensitive=False)
        clear.connect("clicked", lambda _b: self._confirm_purge(dialog, row, clear))
        row.add_suffix(clear)
        group.add(row)
        wipe_row = Adw.ActionRow(
            title="Remove All App Data",
            subtitle="Reset Lightbox completely. Your photos stay untouched")
        wipe = Gtk.Button(label="Remove…", valign=Gtk.Align.CENTER,
                          css_classes=["destructive-action"])
        wipe.connect("clicked", lambda _b: self._confirm_remove_data(dialog))
        wipe_row.add_suffix(wipe)
        group.add(wipe_row)
        page.add(group)
        dialog.add(page)
        self._measure_cache(row, clear)
        dialog.present(self)

    def _folder_groups(self):
        """Sidebar: turn it off. Folder View: turn it off, its layout, covers.
        The sidebar and the folder view are the two ways to change folders, so
        one of them always stays: while one is off, the other's switch is locked."""
        sidebar = Adw.PreferencesGroup(title="Sidebar")
        no_sidebar = Adw.SwitchRow(title="Disable Sidebar",
                                   active=self.config["sidebar_off"])
        sidebar.add(no_sidebar)
        group = Adw.PreferencesGroup(title="Folder View")
        off = Adw.SwitchRow(title="Disable Folder View", active=self.config["folder_view_off"])
        covers = Adw.SwitchRow(title="Use Folder Covers",
                               subtitle="Show one fixed cover per folder instead of rotating photos",
                               active=self.config["strip_covers"])
        layout = Adw.ComboRow(title="Layout", model=Gtk.StringList.new(["Strips", "Single Row"]),
                              selected=1 if self.config["folder_layout"] == "row" else 0)

        def sync():
            no_bar, no_view = self.config["sidebar_off"], self.config["folder_view_off"]
            no_sidebar.set_sensitive(not no_view)
            no_sidebar.set_subtitle(
                "Turn the folder view back on first, so you can still switch folders"
                if no_view else "Switch folders from the folder view instead")
            off.set_sensitive(not no_bar)
            off.set_subtitle(
                "Turn the sidebar back on first, so you can still switch folders"
                if no_bar else "Switch folders from the sidebar only")
            covers.set_sensitive(not no_view)
            layout.set_sensitive(not no_view)

        no_sidebar.connect("notify::active", lambda r, _p: (self.set_sidebar_off(r.get_active()),
                                                            sync()))
        off.connect("notify::active", lambda r, _p: (self.set_folder_view_off(r.get_active()),
                                                     sync()))
        covers.connect("notify::active", lambda r, _p: self.set_strip_covers(r.get_active()))
        layout.connect("notify::selected", lambda r, _p: self.set_folder_layout(
            "row" if r.get_selected() == 1 else "strips"))
        group.add(off)
        group.add(layout)
        group.add(covers)
        sync()
        return sidebar, group

    def set_sidebar_off(self, off):
        if off == self.config["sidebar_off"] or (off and self.config["folder_view_off"]):
            return
        self.config["sidebar_off"] = off
        save_config(self.config)
        if off and not self.overview and self.split.get_show_sidebar():
            self.split.set_show_sidebar(False)

    def set_folder_layout(self, name):
        if name == self.config["folder_layout"]:
            return
        self.config["folder_layout"] = name
        save_config(self.config)
        self.render_overview()                   # rebuilt now if showing, else when opened

    def set_folder_view_off(self, off):
        if off == self.config["folder_view_off"] or (off and self.config["sidebar_off"]):
            return
        self.config["folder_view_off"] = off
        if off and self.overview:
            self.leave_overview()                # back to the folder, sidebar kept
        save_config(self.config)

    def set_strip_covers(self, on):
        if on == self.config["strip_covers"]:
            return
        self.config["strip_covers"] = on
        save_config(self.config)
        self.render_overview()                   # rebuilt now if showing, else when opened

    def _dates_group(self):
        """Dates: how date headings are written, each choice shown as today's
        date in that format."""
        group = Adw.PreferencesGroup(title="Dates")
        now = time.time()
        row = Adw.ComboRow(title="Date Format",
                           model=Gtk.StringList.new([date_label(now, "day", f)
                                                     for f in DATE_FORMATS]),
                           selected=DATE_FORMATS.index(self.config["date_format"]))
        row.connect("notify::selected", lambda r, _p: self.set_date_format(
            DATE_FORMATS[r.get_selected()]))
        group.add(row)
        return group

    def set_date_format(self, fmt):
        if fmt == self.config["date_format"]:
            return
        self.config["date_format"] = fmt
        save_config(self.config)
        if self.cur and self.sort_of(self.cur) == "date":
            self.resort_keeping_place()          # rebuild the headings

    def _measure_cache(self, row, clear):
        """Show the cache's size in `row` (measured off the main thread)."""
        def shown(size):
            if self.finished:
                return False
            row.set_subtitle(f"{GLib.format_size(size)} used. Cleared thumbnails are rebuilt as needed")
            clear.set_sensitive(size > 0)
            return False
        threading.Thread(target=lambda: GLib.idle_add(shown, media.cache_size()),
                         daemon=True).start()

    def _confirm_remove_data(self, parent):
        dialog = Adw.AlertDialog(
            heading="Remove All App Data?",
            body="This deletes your settings, added folders, folder titles, descriptions, "
                 "covers and pins, photo rotations, favorites, shortcuts and thumbnails. "
                 "Your photos and folders on disk are not touched.\n\n"
                 f"{APP_NAME} then closes and starts fresh next time.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("remove", "Remove and Close")
        dialog.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", lambda _d, r: r == "remove" and self.remove_app_data())
        dialog.present(parent)

    def remove_app_data(self):
        """Stop saving, then quit. App.do_shutdown deletes the folders last, so
        nothing is written back after them."""
        freeze()
        app = self.get_application()
        app.remove_data = True
        app.quit()

    def _confirm_purge(self, parent, row, clear):
        dialog = Adw.AlertDialog(heading="Clear Thumbnail Cache?",
                                 body="Thumbnails are rebuilt as needed.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("clear", "Clear")
        dialog.set_response_appearance("clear", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", lambda _d, r: r == "clear" and self._purge(row, clear))
        dialog.present(parent)

    def _purge(self, row, clear):
        """Delete the cached thumbnails on a worker, then show the new size and
        reload what is shown."""
        clear.set_sensitive(False)
        row.set_subtitle("Clearing…")
        def done():
            row.set_subtitle("Cleared. Thumbnails are rebuilt as needed")
            if not self.finished:
                self.refresh()
            return False
        threading.Thread(target=lambda: (media.purge_cache(), GLib.idle_add(done)),
                         daemon=True).start()


def debug_info():
    """The About dialog's Troubleshooting text: what a bug report needs."""
    def os_name():
        for path in ("/run/host/os-release", "/etc/os-release"):   # host first, in Flatpak
            try:
                with open(path) as f:
                    for line in f:
                        if line.startswith("PRETTY_NAME="):
                            return line.split("=", 1)[1].strip().strip('"')
            except OSError:
                continue
        return "unknown"

    sandbox = {"flatpak": "Flatpak portal", "bwrap": "bubblewrap"}.get(
        media.sandbox_kind(), "none")
    return "\n".join((
        f"{APP_NAME} {VERSION}" + (" (Flatpak)" if IN_FLATPAK else " (from source)"),
        f"OS: {os_name()}",
        f"GTK: {Gtk.get_major_version()}.{Gtk.get_minor_version()}.{Gtk.get_micro_version()}",
        f"libadwaita: {Adw.get_major_version()}.{Adw.get_minor_version()}."
        f"{Adw.get_micro_version()}",
        f"GLib: {GLib.MAJOR_VERSION}.{GLib.MINOR_VERSION}.{GLib.MICRO_VERSION}",
        f"Python: {platform.python_version()}, PyGObject {gi.__version__}",
        f"Display: {type(Gdk.Display.get_default()).__name__.replace('Display', '') or 'unknown'}",
        f"ffmpeg: {FFMPEG or 'not found'}",
        f"Video tool sandbox: {sandbox}",
    )) + "\n"
