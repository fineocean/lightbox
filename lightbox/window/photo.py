"""Single view: the photo stage, the strip under the center frame, video and
animated GIF/WebP playback, and full-size loading."""

import os
import sys

from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Gtk

from ..config import save_config
from ..constants import ANIM_EXTS, FAVORITES, PLAYBACK, STRIP_PITCH, STRIP_PX, STRIP_SNAP_MS
from ..media import is_video, load_full, texture_turned, to_texture, turn_pixbuf
from ..util import basename


class PhotoMixin:
    def select_index(self, i, center=True, light=False):
        """Make item i current. `center` glides the strip to it. `light` (while
        scrolling the strip) shows only the thumbnail, leaving full-size loading
        and video until the strip settles."""
        if not 0 <= i < len(self.images):
            return
        if i != self.index:
            for tile in self.bound.get(self.current, ()):
                tile.remove_css_class("current")
            self.index = i
            for tile in self.bound.get(self.current, ()):
                tile.add_css_class("current")
            if self.layout == "single":
                self.present_current(light=light)
            self.save_place()
        if center:                                   # click / arrow keys: the quick glide
            self.strip_anim.set_duration(STRIP_SNAP_MS)
            self.strip_anim.set_easing(Adw.Easing.EASE_OUT_CUBIC)
            self.center_strip(i, animate=True)

    def step(self, delta):
        if not self.images:
            return
        self.select_index(max(0, min(len(self.images) - 1, self.index + delta)))

    # ----- strip under the center frame -----

    def center_strip(self, i, animate):
        """Put item i under the center frame, gliding if `animate`."""
        target = i * STRIP_PITCH
        self.strip_anim.pause()
        if not animate:
            # Applied on the strip's next frames, once it has measured the new
            # contents; scrolling doesn't pick photos until it holds.
            self.pending_center, self.pending_hold = target, 0
            self.wake_strip()
            return
        self.pending_center = None       # a glide replaces any pending jump
        if abs(self.strip_adj.get_value() - target) < 0.5:
            return
        self.strip_anim.set_value_from(self.strip_adj.get_value())
        self.strip_anim.set_value_to(target)
        self.strip_anim.reset()
        self.strip_anim.play()

    def recenter_strip(self):
        self.strip_anim.pause()
        if 0 <= self.index < len(self.images):
            self.pending_center, self.pending_hold = self.index * STRIP_PITCH, 0
        self.wake_strip()

    def on_strip_scrolled(self, adj):
        if self.strip_centering or self.strip_anim.get_state() == Adw.AnimationState.PLAYING:
            return
        if not self.images or self.pending_center is not None:
            return
        if not self.strip_dragging:
            # Touchpad, wheel and flicks pick the photo in on_strip_wheel. Any other
            # change is GTK moving the strip (re-layout, restoring an old spot after
            # being hidden): it never changes the photo; the strip re-centers.
            if abs(adj.get_value() - self.index * STRIP_PITCH) >= 0.5:
                self.recenter_strip()
            return
        i = max(0, min(len(self.images) - 1, round(adj.get_value() / STRIP_PITCH)))
        self.select_index(i, center=False, light=True)
        if self.snap_id:
            GLib.source_remove(self.snap_id)
        self.snap_id = GLib.timeout_add(90, self._snap)    # snap once dragging pauses

    def _snap(self):
        """Dragging stopped: settle the nearest item in the frame and load it fully."""
        self.snap_id = 0
        if self.images:
            self.center_strip(self.index, animate=True)
            if self.layout == "single":
                self.present_current()
        return False

    def move_aim(self, delta, coast=False):
        """Shift the aim point and glide to the photo nearest it. `coast` (a
        flick) glides longer the further it goes and eases out softly."""
        n = len(self.images)
        if not n:
            return
        if self.strip_aim is None:
            self.strip_aim = self.index * STRIP_PITCH
        self.strip_aim = max(0.0, min((n - 1) * STRIP_PITCH, self.strip_aim + delta))
        i = round(self.strip_aim / STRIP_PITCH)
        if i != self.index:
            self.select_index(i, center=False, light=True)
        target = i * STRIP_PITCH
        heading_there = (self.strip_anim.get_state() == Adw.AnimationState.PLAYING
                         and abs(self.strip_anim.get_value_to() - target) < 0.5)
        if not heading_there:
            if coast:
                distance = abs(target - self.strip_adj.get_value())
                self.strip_anim.set_duration(int(min(750, 280 + distance * 0.35)))
                self.strip_anim.set_easing(Adw.Easing.EASE_OUT_QUINT)
            else:
                self.strip_anim.set_duration(STRIP_SNAP_MS)
                self.strip_anim.set_easing(Adw.Easing.EASE_OUT_CUBIC)
            self.center_strip(i, animate=True)       # glides from wherever it is now
            if abs(self.strip_adj.get_value() - target) < 0.5:
                self._strip_settled()

    def on_strip_wheel(self, ctl, dx, dy):
        delta = dx if abs(dx) > abs(dy) else dy
        if ctl.get_unit() == Gdk.ScrollUnit.WHEEL:
            delta *= STRIP_PITCH                      # one notch, one photo
        else:
            self.strip_touching = True                # touchpad: follows the fingers
        self.move_aim(delta)
        return True                                   # we scroll the strip, not GTK

    def on_strip_release(self):
        """Fingers lifted: the strip is already gliding to a photo center.
        The next gesture starts from that photo."""
        self.strip_touching = False
        self.strip_aim = None

    def on_strip_fling(self, _ctl, vx, vy):
        """A flick carries the aim further, still landing on a photo."""
        v = vx if abs(vx) >= abs(vy) else vy          # px/s along the strip
        self.move_aim(v * 0.3, coast=True)
        self.strip_aim = None

    def _strip_settled(self):
        """The strip came to rest on a photo: show it fully."""
        if not self.strip_touching:
            self.strip_aim = None
        if self.images and self.layout == "single":
            self.present_current()

    def on_strip_frame(self):
        """Each frame while needed (wake_strip): size the end spacers to the
        strip's width, and apply a pending center. Returns True to run again."""
        if not self.strip.get_mapped():
            return False                 # hidden: mapping it again re-centers and wakes this
        page = self.strip_adj.get_page_size()
        pad = max(0, round(page / 2 - STRIP_PITCH / 2) - 6) if page else 0
        if pad != self.pad_w:
            self.pad_w = pad
            for tile in self.pad_tiles:
                tile.set_size_request(pad, STRIP_PX)
            if self.index >= 0:
                self.pending_center, self.pending_hold = self.index * STRIP_PITCH, 0
        if self.pending_center is not None and page:
            target = self.pending_center
            if abs(self.strip_adj.get_value() - target) < 0.5:
                # Settled once it holds for 4 frames: right after the strip is
                # shown again, GTK can still restore an old scroll spot.
                self.pending_hold += 1
                if self.pending_hold >= 4:
                    self.pending_center = None
            else:
                self.pending_hold = 0
                # GTK estimates the size of rows it hasn't shown. Until the end
                # spacer has been on screen, the strip is measured too short
                # and the last photos can't be reached. Scrolling as far as
                # allowed shows the spacer; its real width arrives next frame.
                self.strip_centering = True
                self.strip_adj.set_value(min(target, self.strip_adj.get_upper() - page))
                self.strip_centering = False
        return self.pending_center is not None

    # ----- turning photos (in the app only: the files are never changed) -----

    def turn_of(self, path):
        """Degrees clockwise the photo is turned in the app (0, 90, 180, 270)."""
        return self.config["turns"].get(path, 0)

    def can_rotate(self):
        path = self.current
        return (self.layout == "single" and not getattr(self, "overview", False)
                and self.stack.get_visible_child_name() == "photo"
                and path is not None and not is_video(path))

    def update_rotate_btn(self):
        """The header's photo buttons: rotate, and the favorite heart."""
        self.rotate_btn.set_visible(self.can_rotate())
        self.update_heart_btn()

    def rotate(self, delta):
        """Turn the current photo `delta` degrees clockwise (a rotate shortcut
        or the header button). Its thumbnail turns at once everywhere; the full
        image follows from a worker."""
        if not self.can_rotate():
            return
        path = self.current
        turn = (self.turn_of(path) + delta) % 360
        if turn:
            self.config["turns"][path] = turn
        else:
            self.config["turns"].pop(path, None)
        save_config(self.config)
        self.full.drop(path)
        old = self.thumbs.get(path)
        if old is not None:
            tex = texture_turned(old, delta % 360)
            self.thumbs.put(path, tex)
            for tile in list(self.bound.get(path, ())):
                tile.fill(path, tex, self.durations.get(path))
            for tile in self.cover_tiles.get(path, ()):
                tile.pic.set_paintable(tex)
        else:
            self.failed.discard(path)
            self.request_thumb(path)
        self.reshaped(path)                          # mosaic, feed and folder view follow
        for folder in (os.path.dirname(path), FAVORITES):
            strip = self.overview_tiles.get(folder)
            if strip is not None:
                strip.retexture(path)
        self.zoom.reset()
        self.presented = None
        self.present_current()

    # ----- the stage -----

    def present_current(self, light=False):
        """Show the current item on the stage and preload its neighbors."""
        i, n = self.index, len(self.images)
        if not 0 <= i < n or self.overview:
            return
        path = self.images[i]
        self.update_rotate_btn()
        self.heading.set_title(basename(path))
        self.heading.set_subtitle(self.folder_title(self.cur))
        self.update_arrows()
        if path != self.zoom_path:          # a new photo starts fitted
            self.zoom_path = path
            self.zoom.reset()
        if light:
            # Scrolling through: preview only.
            self.stop_video()
            self.picture.set_paintable(self.full.get(path) or self.thumbs.get(path))
            self.stage_stack.set_visible_child_name("picture")
            if not PLAYBACK:
                self.play_btn.set_visible(False)
            return
        if self.presented == path:
            return
        self.stop_anim()
        if not PLAYBACK:
            self.play_btn.set_visible(is_video(path))
        if is_video(path) and PLAYBACK:
            self.picture.set_paintable(None)
            self.video.set_file(Gio.File.new_for_path(path))
            stream = self.video.get_media_stream()
            if stream:                            # videos start muted; the controls unmute
                self.mute_when_prepared(stream)
            self.stage_stack.set_visible_child_name("video")
        else:
            self.stop_video()
            self.picture.set_paintable(self.full.get(path) or self.thumbs.get(path))
            self.stage_stack.set_visible_child_name("picture")
            self.fetch_full(path)
            if path.lower().endswith(ANIM_EXTS):
                self.start_anim(path)
        for j in (i + 1, i - 1):
            if 0 <= j < n and not is_video(self.images[j]):
                self.fetch_full(self.images[j])
        self.presented = path

    def fetch_full(self, path):
        if path in self.full or path in self.full_loading:
            return
        self.full_loading.add(path)
        turn, gen = self.turn_of(path), self.decode_gen

        def job():
            try:
                tex = load_full(path, turn)
            except Exception:
                tex = None
            GLib.idle_add(self._full_done, path, tex, turn, gen)

        self.full_pool.submit(job)

    def _full_done(self, path, tex, turn, gen):
        if self.finished:
            return False
        if gen != self.decode_gen:            # started before a refresh: maybe the old file
            if self.current == path:
                self.fetch_full(path)
            return False
        self.full_loading.discard(path)
        if turn != self.turn_of(path):        # turned while it loaded: load it again
            if self.current == path:
                self.fetch_full(path)
            return False
        if tex is not None:
            self.full.put(path, tex)
            if self.current == path and self.anim_iter is None:
                self.picture.set_paintable(tex)
        return False

    # ----- video -----

    def toggle_play(self):
        if not PLAYBACK:                 # no player: open it in the system's
            path = self.current
            if path and is_video(path):
                launcher = Gtk.FileLauncher.new(Gio.File.new_for_path(path))
                launcher.launch(self, None, self._launched)
            return
        stream = self.video.get_media_stream()
        if stream:
            stream.set_playing(not stream.get_playing())

    def toggle_mute(self):
        """M: mute or unmute the video showing (the controls' speaker follows)."""
        stream = self.video.get_media_stream()
        if not (stream and stream.is_prepared()):   # before that it's about to be muted anyway
            return
        if stream.get_muted():
            # The controls drop the volume to 0 while muted: bring it back
            # first, or the controls see 0 and mute again.
            if stream.get_volume() == 0:
                stream.set_volume(getattr(self, "video_volume", 1.0))
            stream.set_muted(False)
        else:
            if stream.get_volume() > 0:
                self.video_volume = stream.get_volume()
            stream.set_muted(True)

    @staticmethod
    def mute_when_prepared(stream):
        """Mute a new video. Muting before GStreamer's player exists is lost
        (and logs criticals), so it waits for the stream to be prepared."""
        if stream.is_prepared():
            stream.set_muted(True)
            return

        def prepared(s, _p):
            if s.is_prepared():
                s.disconnect(handler)
                s.set_muted(True)
        handler = stream.connect("notify::prepared", prepared)

    def _launched(self, launcher, result):
        try:
            launcher.launch_finish(result)
        except GLib.Error as e:          # no video player installed, or dismissed
            print(f"lightbox: couldn't open the video ({e.message})", file=sys.stderr)

    def stop_video(self):
        self.stop_anim()
        self.presented = None
        # Clearing a player that never had a file trips GStreamer assertions.
        if self.video is not None and self.video.get_file() is not None:
            stream = self.video.get_media_stream()
            if stream:
                stream.pause()
            self.video.set_file(None)

    # ----- animated GIF / WebP, played frame by frame with GdkPixbuf's iterator -----

    def start_anim(self, path):
        gen = self.anim_gen

        def job():
            try:
                anim = GdkPixbuf.PixbufAnimation.new_from_file(path)
                if anim.is_static_image():
                    return
            except GLib.Error:
                return
            GLib.idle_add(self._anim_ready, gen, path, anim)

        self.full_pool.submit(job)

    def _anim_ready(self, gen, path, anim):
        if gen == self.anim_gen and self.current == path and self.layout == "single":
            self.anim_iter = anim.get_iter(None)
            self._anim_frame(gen)
        return False

    def _anim_frame(self, gen):
        if gen != self.anim_gen or self.anim_iter is None:
            return False
        it = self.anim_iter
        self.anim_timer = 0                  # the earlier timer has fired
        self.picture.set_paintable(to_texture(turn_pixbuf(it.get_pixbuf(), self.turn_of(self.current))))
        delay = it.get_delay_time()
        if delay >= 0:
            def advance():
                if gen == self.anim_gen and self.anim_iter is it:
                    it.advance(None)
                    self._anim_frame(gen)
                return False
            self.anim_timer = GLib.timeout_add(max(delay, 20), advance)
        return False

    def stop_anim(self):
        self.anim_gen += 1
        self.anim_iter = None
        if self.anim_timer:
            GLib.source_remove(self.anim_timer)
            self.anim_timer = 0
