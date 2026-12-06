"""Favorites (Settings > Favorites): photos marked with the heart button or
its shortcut, saved in the app's settings only. Each root's favorites show as
one folder, newest first: a row at the top of the sidebar and the first strip
of the folder view. FAVORITES is used as its folder path, so it keeps its own
view, sort and place like any folder."""

import os

from .. import keys
from ..config import save_config
from ..constants import FAVORITES, HEART_ICON, HEART_OUTLINE_ICON
from ..media import list_media
from ..util import inside
from ..widgets import FolderRow


class FavoritesMixin:
    def folder_media(self, folder):
        """A folder's photos in name order; Favorites' newest favorite first.
        (Also run by the folder view's workers.)"""
        if folder == FAVORITES:                  # the open root's favorites only
            root = self.root
            return [p for p in reversed(list(self.config["favorites"]))
                    if root and inside(p, root) and os.path.isfile(p)]
        return list_media(folder)

    def is_favorite(self, path):
        return path in self.config["favorites"]

    def shows_heart(self, path):
        """Does a mosaic / grid tile mark this photo as a favorite? Not inside
        Favorites, where every photo is one."""
        return (self.config["favorites_on"] and self.cur != FAVORITES
                and self.is_favorite(path))

    def update_hearts(self, paths=None):
        """Mosaic / grid tiles showing `paths` (else all) follow their favorite state."""
        for path in (self.bound if paths is None else paths):
            for tile in self.bound.get(path, ()):
                if tile.has_css_class("mosaic-tile"):
                    tile.set_favorite(self.shows_heart(path))

    # ----- the heart -----

    def can_favorite(self):
        """The single view showing a photo or video, with favorites on."""
        return (self.config["favorites_on"] and self.layout == "single"
                and not getattr(self, "overview", False)
                and self.stack.get_visible_child_name() == "photo"
                and self.current is not None)

    def update_heart_btn(self):
        shown = self.can_favorite()
        self.heart_btn.set_visible(shown)
        if shown:
            on = self.is_favorite(self.current)
            self.heart_btn.set_icon_name(HEART_ICON if on else HEART_OUTLINE_ICON)
            self.heart_btn.set_tooltip_text(
                ("Remove from Favorites" if on else "Add to Favorites")
                + keys.hint(self.config, "favorite"))

    def toggle_favorite(self):
        """The heart button or its shortcut. A photo unfavorited inside
        Favorites stays listed until the single view is left, so the view
        doesn't jump (drop_unfavorited)."""
        if not self.can_favorite():
            return
        path, favorites = self.current, self.config["favorites"]
        if path in favorites:
            favorites.remove(path)
        else:
            favorites.append(path)
        save_config(self.config)
        self.update_heart_btn()
        self.update_hearts([path])
        self.render_favorites_row()
        self.render_overview()             # its strip: rebuilt when the folder view opens

    def drop_unfavorited(self):
        """Leaving the single view inside Favorites: photos unfavorited there
        (kept so the single view didn't jump) leave the list now. The current
        one, if unfavorited, gives way to the next favorite (else the one
        before). Returns True if none are left (the empty page then shows)."""
        if self.cur != FAVORITES:
            return False
        kept = [p for p in self.images if self.is_favorite(p)]
        if len(kept) == len(self.images):
            return False
        if not kept:
            self.show_folder(FAVORITES)
            return True
        current = self.current
        if current is not None and not self.is_favorite(current):
            later = [p for p in self.images[self.index + 1:] if self.is_favorite(p)]
            earlier = [p for p in self.images[:self.index] if self.is_favorite(p)]
            current = later[0] if later else earlier[-1]
        self.apply_order(kept)
        if current in self.image_pos and self.image_pos[current] != self.index:
            self.select_index(self.image_pos[current], center=False)
            self.center_strip(self.index, animate=False)
        return False

    def set_favorites_on(self, on):
        """Settings: show or hide the heart and the Favorites folder. The
        favorites are kept while it is off."""
        if on == self.config["favorites_on"]:
            return
        self.config["favorites_on"] = on
        save_config(self.config)
        self.render_favorites_row()
        self.render_overview()
        self.update_heart_btn()
        self.update_hearts()
        if not on and self.cur == FAVORITES:
            self.show_folder(self.first_folder())

    # ----- its sidebar row -----

    def render_favorites_row(self):
        """The Favorites row at the top of the sidebar: its cover, and how many
        there are under the name."""
        for row in self.fav_grid.rows():
            self.fav_grid.remove(row)
            for cover, tiles in list(self.cover_tiles.items()):
                if row in tiles:
                    tiles.remove(row)
                    if not tiles:            # else its thumbnail would still be loaded
                        del self.cover_tiles[cover]
        self.folder_tiles.pop(FAVORITES, None)
        on = self.config["favorites_on"] and bool(self.root)
        self.fav_grid.set_visible(on)
        self.fav_sep.set_visible(on)
        if not on:
            return
        media = self.folder_media(FAVORITES)
        # The cover chosen for it (Set as Folder Cover inside Favorites) while
        # still a favorite in this root, else the newest favorite.
        chosen = self.config["covers"].get(FAVORITES)
        cover = chosen if chosen in media else (media[0] if media else None)
        self.folder_covers[FAVORITES] = cover    # the folder view's covers-only mode
        tile = FolderRow(FAVORITES, cover, self.root, False)
        tile.connect("clicked", lambda _b: self.folder_clicked(FAVORITES))
        tile.set_title(self.folder_title(FAVORITES))
        n = len(media)
        tile.set_detail(f"{n} photo" if n == 1 else f"{n} photos" if n else
                        "None yet")
        if self.cur == FAVORITES:
            tile.add_css_class("current")
        self.folder_tiles[FAVORITES] = tile
        if cover:
            self.cover_tiles.setdefault(cover, []).append(tile)
            tile.pic.set_paintable(self.thumbs.get(cover))
            self.request_thumb(cover)
        self.fav_grid.append(tile)

    # ----- housekeeping -----

    def forget_favorites(self, gone=None, root=None):
        """Drop favorites that are deleted (`gone`, from housekeeping) or under
        a removed root (`root`, unless another root still holds them)."""
        favorites = self.config["favorites"]
        if root is not None:
            others = self.config["roots"]
            drop = {p for p in favorites if inside(p, root)
                    and not any(inside(p, r) for r in others)}
        else:
            drop = {p for p in gone or () if not os.path.exists(p)}
        kept = [p for p in favorites if p not in drop]
        if len(kept) != len(favorites):
            favorites[:] = kept
            save_config(self.config)
            self.render_favorites_row()
            self.render_overview()
        return False
