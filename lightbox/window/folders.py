"""Roots (the folder picker), the sidebar folder list, and the right-click
menus: pin, rename, describe, exclude, cover."""

import os
import threading

from gi.repository import Gdk, Gio, GLib, Gtk

from ..config import save_config
from ..constants import APP_NAME, DESCRIPTION_MAX, FAVORITES, TITLE_MAX
from ..media import photo_folders
from ..util import basename, inside
from ..widgets import FolderRow, RootRow


class FoldersMixin:
    # ----- roots -----

    def rebuild_roots(self, select=None, cur=None, photo=None):
        """Open root `select` (else the first), or show the welcome page if there
        are no roots."""
        roots = self.config["roots"]
        target = select if select in roots else (roots[0] if roots else None)
        if target:
            self.open_root(target, cur, photo)
        else:
            if self.end_overview():        # nothing left for the folder view to show
                save_config(self.config)
                with self.layout_switch.handler_block(self.layout_switch_handler):
                    self.layout_switch.set_active_name(self.config["layout"])
            self.root = self.cur = None
            self.scan_gen += 1
            self.folders = []
            self.render_folders()
            self.show_folder(None)
            self.stack.set_visible_child_name("welcome")
        self.refresh_root_picker()

    def refresh_root_picker(self):
        self.root_label.set_label(basename(self.root) if self.root else APP_NAME)
        self.root_list.remove_all()
        for path in self.config["roots"]:
            self.root_list.append(RootRow(path, path == self.root, self.remove_root))
        self.root_list.set_visible(bool(self.config["roots"]))
        self.root_list_sep.set_visible(bool(self.config["roots"]))
        self.restore_btn.set_visible(
            bool(self.root) and any(inside(p, self.root) for p in self.config["excluded"]))

    def on_root_row(self, _list, row):
        self.root_popover.popdown()
        if row.path != self.root:
            self.open_root(row.path)
            self.refresh_root_picker()

    def add_roots(self):
        dlg = Gtk.FileDialog(title=f"Add Folders to {APP_NAME}")
        if self.root:
            dlg.set_initial_folder(Gio.File.new_for_path(os.path.dirname(self.root)))
        dlg.select_multiple_folders(self, None, self._roots_chosen)

    def _roots_chosen(self, dlg, res):
        try:
            files = dlg.select_multiple_folders_finish(res)
        except GLib.Error:
            return
        added = None
        for i in range(files.get_n_items()):
            path = files.get_item(i).get_path()
            if path and path not in self.config["roots"]:
                self.config["roots"].append(path)
                added = added or path
        if added:
            save_config(self.config)
            self.rebuild_roots(added)

    def remove_root(self, path):
        self.root_popover.popdown()
        if path in self.config["roots"]:
            self.config["roots"].remove(path)
            self.config["folder_orders"].pop(path, None)
            # Its folders' settings go too, unless another root still holds them.
            others = self.config["roots"]
            self.drop_folder_settings(
                lambda p: inside(p, path) and not any(inside(p, r) for r in others),
                lambda _folder, _cover: False)
            turns = self.config["turns"]             # its photos' turns go the same way
            for p in [p for p in turns if inside(p, path) and not any(inside(p, r) for r in others)]:
                del turns[p]
            save_config(self.config)
            self.forget_favorites(root=path)         # and its favorites
            keep = self.root if self.root != path else None
            self.rebuild_roots(keep, self.cur if keep else None, self.current)

    def open_root(self, root, cur=None, photo=None, keep=False):
        """Scan `root` for photo folders in the background, then show `cur`.
        `keep` (a rescan): show the folder and photo current when it lands."""
        if root != self.root and self.folders:
            # The old root's rows go now: dragging or browsing them while the
            # new root is scanned would mix the two up.
            self.folders = []
            self.render_folders()
        self.root = root
        self.scan_gen += 1
        gen = self.scan_gen
        # A newer scan (root switch, refresh) stops this one where it is.
        threading.Thread(target=lambda: GLib.idle_add(
            self._folders_found, gen, photo_folders(root, lambda: gen != self.scan_gen),
            cur, photo, keep), daemon=True).start()

    def refresh(self):
        """Refresh: rescan, and drop everything decoded in memory so edited
        photos show their new content (the disk cache is keyed by modification
        time). Loads under way are dropped when they finish (decode_gen)."""
        self.decode_gen += 1
        self.pending.clear()
        self.full_loading.clear()
        self.feed_loading.clear()
        self.failed.clear()
        self.thumbs.clear()
        self.full.clear()
        self.feed_cache.clear()
        self.durations.clear()
        self.refresh_dates()
        self.unmeasurable.clear()
        self.presented = None
        if self.root:
            self.open_root(self.root, keep=True)

    # ----- folder list -----

    def _folders_found(self, gen, folders, cur, photo, keep):
        if gen != self.scan_gen:
            return False
        if keep:                       # where you are now, not when the refresh started
            cur, photo = self.cur, self.current
        self.folders = folders
        self.forget_missing_folders()
        self.render_folders()
        if cur not in self.folder_tiles:
            cur, photo = self.first_folder(), None
        self.show_folder(cur, photo)
        return False

    def forget_missing_folders(self):
        """Drop the settings (pins, exclusions, covers, order, views, ...) of
        folders under this root that no longer exist, so a new folder at the
        same path starts fresh. Only for the root just scanned, so folders on
        an unplugged drive keep theirs."""
        root = self.root
        if not root or not os.path.isdir(root):
            return
        gone = lambda p: inside(p, root) and not os.path.isdir(p)
        stale_cover = lambda f, c: inside(f, root) and not os.path.isfile(c)
        changed = self.drop_folder_settings(gone, stale_cover)
        order = self.config["folder_orders"].get(root)
        if order is not None:
            kept = [p for p in order if not gone(p)]
            if kept != order:
                self.config["folder_orders"][root] = kept
                changed = True
        if changed:
            save_config(self.config)

    def drop_folder_settings(self, gone, stale_cover):
        """Remove the per-folder settings of every folder `gone(path)` picks,
        and covers `stale_cover(folder, file)` picks. Returns True if any went."""
        cfg, changed = self.config, False
        for key in ("pinned", "excluded"):
            kept = [p for p in cfg[key] if not gone(p)]
            changed |= len(kept) != len(cfg[key])
            cfg[key] = kept
        for key in ("folder_layouts", "mosaic_styles", "descriptions", "titles",
                    "sorts", "date_levels", "places"):
            for p in [p for p in cfg[key] if gone(p)]:
                del cfg[key][p]
                changed = True
        for folder in [f for f, c in cfg["covers"].items() if gone(f) or stale_cover(f, c)]:
            del cfg["covers"][folder]
            changed = True
        return changed

    def first_folder(self):
        """The folder to open when none is chosen: the first in the sidebar,
        else Favorites (every folder excluded or gone), else None."""
        for grid in (self.pinned_grid, self.folder_grid):
            tile = grid.get_first_child()
            if tile:
                return tile.path
        return FAVORITES if FAVORITES in self.folder_tiles else None

    def render_folders(self):
        """Rebuild the sidebar's folder rows (and the folder view's strips)."""
        for tile in self.folder_tiles.values():
            tile.get_parent().remove(tile)
        self.folder_tiles.clear()
        self.cover_tiles.clear()

        excluded = set(self.config["excluded"])
        chosen = self.config["covers"]
        covers = {p: chosen[p] if os.path.isfile(chosen.get(p, "")) else c
                  for p, c in self.folders if p not in excluded}
        self.folder_covers = covers        # the folder view can show these (strip_covers)
        natural = [p for p, _c in self.folders if p in covers]
        saved = self.config["folder_orders"].get(self.root, [])
        rank = {p: i for i, p in enumerate(saved)}
        ordered = sorted(natural, key=lambda p: (p not in rank, rank.get(p, 0)))
        pinned = [p for p in ordered if p in self.config["pinned"]]
        rest = [p for p in ordered if p not in self.config["pinned"]]
        for grid, paths in ((self.pinned_grid, pinned), (self.folder_grid, rest)):
            for path in paths:
                tile = FolderRow(path, covers[path], self.root, grid is self.pinned_grid)
                # A click while editing the row's text is for the text field.
                tile.connect("clicked", lambda b, p=path: b.editing is None
                             and self.folder_clicked(p))
                click = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
                click.connect("pressed", self.on_tile_menu, tile)
                tile.add_controller(click)
                if path == self.cur:
                    tile.add_css_class("current")
                tile.set_title(self.folder_title(path))
                tile.set_detail(self.config["descriptions"].get(path))
                self.folder_tiles[path] = tile
                # A list: Favorites' row can share a cover with a folder's.
                self.cover_tiles.setdefault(covers[path], []).append(tile)
                grid.append(tile)
                tile.pic.set_paintable(self.thumbs.get(covers[path]))
                self.request_thumb(covers[path])
        self.pinned_grid.set_visible(bool(pinned))
        self.pin_sep.set_visible(bool(pinned) and bool(rest))
        self.render_favorites_row()
        self.render_overview()

    # ----- menus -----

    def on_tile_menu(self, gesture, _n, x, y, tile):
        """Right-click on a sidebar folder row."""
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        menu = Gio.Menu()
        pin = Gio.MenuItem.new(
            "Unpin Folder" if tile.path in self.config["pinned"] else "Pin Folder", None)
        pin.set_action_and_target_value("win.pin", GLib.Variant("s", tile.path))
        menu.append_item(pin)
        rename = Gio.MenuItem.new("Rename…", None)
        rename.set_action_and_target_value("win.rename", GLib.Variant("s", tile.path))
        menu.append_item(rename)
        describe = Gio.MenuItem.new("Edit Description…", None)
        describe.set_action_and_target_value("win.describe", GLib.Variant("s", tile.path))
        menu.append_item(describe)
        if self.root in self.config["folder_orders"]:
            menu.append("Reset Folder Order", "win.reset-folder-order")
        exclude = Gio.MenuItem.new("Exclude Folder", None)
        exclude.set_action_and_target_value("win.exclude", GLib.Variant("s", tile.path))
        menu.append_item(exclude)
        self.popup_menu(menu, tile, x, y)

    def on_strip_menu(self, gesture, x, y, strip):
        """Right-click on a folder in the folder view: edit its title or
        description in place there."""
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        if strip.path == FAVORITES:
            return                            # Favorites can't be renamed or described
        menu = Gio.Menu()
        for label, action in (("Rename…", "win.rename"), ("Edit Description…", "win.describe")):
            item = Gio.MenuItem.new(label, None)
            item.set_action_and_target_value(action, GLib.Variant("s", strip.path))
            menu.append_item(item)
        self.popup_menu(menu, strip, x, y)

    def on_media_menu(self, gesture, x, y, tile):
        """Right-click on a photo in the mosaic."""
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        menu = Gio.Menu()
        menu.append_submenu("Sort By", self.sort_menu())
        cover = Gio.MenuItem.new("Set as Folder Cover", None)
        cover.set_action_and_target_value("win.set-cover", GLib.Variant("s", tile.path))
        menu.append_item(cover)
        self.popup_menu(menu, tile, x, y)

    # These run from a right-click menu attached to a folder row. Rebuilding the
    # list replaces that row, so it waits (idle_add) until the menu has closed.

    def edit_in_row(self, path, line, save):
        """Edit a folder's title or description in place: in its strip when
        the folder view shows, else in its sidebar row."""
        if self.overview and path in self.overview_tiles:
            def start_in_strip():
                strip = self.overview_tiles.get(path)
                if strip is not None and self.overview:
                    strip.start_edit(line, lambda text: save(path, text))
                return False
            GLib.idle_add(start_in_strip)     # after the menu has closed and released focus
            return

        def start():
            tile = self.folder_tiles.get(path)
            if tile is not None:
                tile.start_edit(line, lambda text: save(path, text))
            return False
        if self.overview:
            self.leave_overview()
        if not self.split.get_show_sidebar():
            self.split.set_show_sidebar(True)
        GLib.idle_add(start)          # after the menu has closed and released focus

    def edit_description(self, path):
        self.edit_in_row(path, "detail", self.set_description)

    def edit_title(self, path):
        self.edit_in_row(path, "name", self.set_title)

    def folder_title(self, path):
        """The name the app shows for a folder: the title given in the app, else
        its real name. Titles live in the settings; the folder is not renamed."""
        if path == FAVORITES:
            return "Favorites"
        return self.config["titles"].get(path) or basename(path)

    def set_title(self, path, text):
        text = " ".join(text.split())[:TITLE_MAX].strip()
        if text and text != basename(path):
            self.config["titles"][path] = text
        else:
            self.config["titles"].pop(path, None)     # empty: back to the real name
        save_config(self.config)
        if path in self.folder_tiles:
            self.folder_tiles[path].set_title(self.folder_title(path))
        self.overview_texts(path)
        if path == self.cur and not self.overview:    # the headers show it too
            if self.layout == "single" and self.current:
                self.heading.set_subtitle(self.folder_title(path))
            else:
                self.heading.set_title(self.folder_title(path))

    def set_description(self, path, text):
        text = " ".join(text.split())[:DESCRIPTION_MAX].strip()   # one line; empty clears it
        if text:
            self.config["descriptions"][path] = text
        else:
            self.config["descriptions"].pop(path, None)
        save_config(self.config)
        if path in self.folder_tiles:
            self.folder_tiles[path].set_detail(text)
        self.overview_texts(path)

    def set_cover(self, path):
        # Inside Favorites, the photo becomes Favorites' cover, not its folder's.
        folder = FAVORITES if self.cur == FAVORITES else os.path.dirname(path)
        self.config["covers"][folder] = path
        save_config(self.config)
        GLib.idle_add(self.render_folders)

    def toggle_pin(self, path):
        pinned = self.config["pinned"]
        if path in pinned:
            pinned.remove(path)
        else:
            pinned.append(path)
        save_config(self.config)
        GLib.idle_add(self.render_folders)

    def exclude(self, path):
        if path not in self.config["excluded"]:
            self.config["excluded"].append(path)
        if path in self.config["pinned"]:
            self.config["pinned"].remove(path)
        save_config(self.config)

        def apply():
            self.render_folders()
            if self.cur == path:
                self.show_folder(self.first_folder())
            self.refresh_root_picker()
        GLib.idle_add(apply)

    def restore_excluded(self):
        if not self.root:
            return
        self.config["excluded"] = [p for p in self.config["excluded"] if not inside(p, self.root)]
        save_config(self.config)
        self.render_folders()
        if not self.images:
            self.show_folder(self.first_folder())
        self.refresh_root_picker()
