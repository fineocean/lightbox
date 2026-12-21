"""Thumbnails: loaded in the background, cached, and bound to whichever tiles
(strip, mosaic, feed, folder rows) are showing each photo."""

import os

from gi.repository import GLib

from ..constants import FAVORITES, PLAYBACK, STRIP_PX
from ..media import is_video, load_thumb


class ThumbsMixin:
    def on_strip_bind(self, _f, item):
        """A strip tile gets a photo, or becomes an end spacer (empty path) that
        lets the first and last photos reach the center frame."""
        tile, path = item.get_child(), item.get_item().get_string()
        tile.add_css_class("strip-tile")
        if not path:
            self.unbind_tile(tile)
            self.pad_tiles.add(tile)
            tile.pic.set_visible(False)
            tile.set_size_request(self.pad_w, STRIP_PX)
            return
        if tile in self.pad_tiles:
            self.pad_tiles.discard(tile)
            tile.pic.set_visible(True)
            tile.set_size_request(-1, -1)
        self.bind_tile(tile, path)
        (tile.add_css_class if path == self.current else tile.remove_css_class)("current")

    def on_strip_unbind(self, _f, item):
        tile = item.get_child()
        self.pad_tiles.discard(tile)
        tile.pic.set_visible(True)
        tile.set_size_request(-1, -1)
        tile.remove_css_class("current")
        self.unbind_tile(tile)

    def bind_tile(self, tile, path):
        """Show `path` on `tile`: its thumbnail now if in memory, else once loaded."""
        if tile.path == path:
            return
        self.unbind_tile(tile)
        self.bound.setdefault(path, set()).add(tile)
        tile.fill(path, self.thumbs.get(path), self.durations.get(path))
        self.request_thumb(path)

    def unbind_tile(self, tile):
        if tile.path is not None:
            tiles = self.bound.get(tile.path)
            if tiles is not None:
                tiles.discard(tile)
                if not tiles:
                    del self.bound[tile.path]
            tile.fill(None, None, None)

    def request_thumb(self, path):
        # A thumbnail dropped from memory loads again from the disk cache;
        # failed ones are not retried.
        if path in self.thumbs or path in self.pending or path in self.failed:
            return
        self.pending.add(path)
        self.thumb_pool.submit(self._thumb_job, path, self.turn_of(path), self.decode_gen)

    def _thumb_job(self, path, turn, gen):
        """(Worker.) Skips photos no tile shows any more."""
        tex, dur, wanted = None, None, False
        if path in self.bound or path in self.cover_tiles:
            wanted = True
            try:
                tex, dur = load_thumb(path, turn)
            except Exception:
                tex = None
        GLib.idle_add(self._thumb_done, path, tex, dur, wanted, turn, gen)

    def _thumb_done(self, path, tex, dur, wanted, turn, gen):
        if self.finished:
            return False
        if gen != self.decode_gen:        # started before a refresh: maybe the old file
            if path in self.bound or path in self.cover_tiles:
                self.request_thumb(path)
            return False
        self.pending.discard(path)
        if wanted and turn != self.turn_of(path):
            # Turned while it loaded: the turned thumbnail is in memory already
            # (rotate), else load it again the new way.
            if path not in self.thumbs:
                self.request_thumb(path)
            return False
        if not wanted:
            # A tile asked for it again after the worker skipped it (that ask
            # found it pending): load it now.
            if path in self.bound or path in self.cover_tiles:
                self.request_thumb(path)
            return False
        if dur:
            self.durations[path] = dur
        if tex is None:
            self.failed.add(path)
            return False
        self.thumbs.put(path, tex)
        for tile in self.cover_tiles.get(path, ()):
            tile.pic.set_paintable(tex)
        for tile in list(self.bound.get(path, ())):
            tile.fill(path, tex, dur)
        # The single view shows the thumbnail until the full image is in. A video
        # shows its player instead, except in the no-playback build.
        if self.current == path and (not PLAYBACK or not is_video(path)) and path not in self.full:
            self.picture.set_paintable(tex)
        if self.fix_orientation(path, tex):
            self.reshaped(path, settle=True)
        return False

    def fix_orientation(self, path, tex):
        """The decoded thumbnail has the true orientation (the header scan misses
        some, such as HEIC rotations): turn the stored shape if it disagrees.
        Returns True if it did."""
        size = self.media_size_of(path)
        if not size:
            return False                  # not measured yet: checked when it is (mosaic.py)
        tw, th = tex.get_width(), tex.get_height()
        if abs(tw - th) <= 0.1 * max(tw, th) or (tw > th) == (size[0] > size[1]):
            return False
        entry = self.dims[path]
        entry[1], entry[2] = entry[2], entry[1]
        self.dims_dirty = True
        return True

    def reshaped(self, path, settle=False):
        """A photo's stored shape turned: everything showing it follows. With
        `settle`, the mosaic waits for more (queue_relayout)."""
        self.queue_relayout(settle)
        self.feed_cache.drop(path)                   # decoded at the wrong shape
        self.feed_loading.pop(path, None)            # and one under way is too
        for item in self.feed_bound.get(path, ()):   # feed items showing it now
            item.aspect = self.aspect(path)
            item.drop_slices()
            item.requested = 0
            item.queue_resize()
        for folder in (os.path.dirname(path), FAVORITES):
            strip = self.overview_tiles.get(folder)
            if strip is not None:
                strip.reshape(path, self.aspect(path))
