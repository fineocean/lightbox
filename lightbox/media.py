"""Finding, measuring and decoding photos and videos."""

import hashlib
import json
import os
import re
import signal
import struct
import subprocess
import sys
import threading
import time

from gi.repository import Gdk, GdkPixbuf, GLib

from .constants import (BWRAP, CACHE, EXTS, FEED_MAX_PIXELS, FFMPEG, FFPROBE, FLATPAK_SPAWN, FULL_CAP,
                        IN_FLATPAK, MAX_DEPTH, SLICE_PX, THUMB_DISK, THUMB_LONG, THUMB_MIN,
                        THUMB_PX, VIDEO_EXTS)
from .util import natkey


def is_video(path):
    return os.path.splitext(path)[1].lower() in VIDEO_EXTS


def is_media(entry):
    try:
        ext = os.path.splitext(entry.name)[1].lower()
        return (ext in EXTS or ext in VIDEO_EXTS) and entry.is_file()
    except OSError:
        return False


def is_subdir(entry):
    try:
        return entry.is_dir(follow_symlinks=False) and not entry.name.startswith(".")
    except OSError:
        return False


def list_media(path):
    """The photos and videos directly in `path`, in natural name order."""
    try:
        entries = sorted(os.scandir(path), key=lambda e: natkey(e.name))
    except OSError:
        return []
    return [e.path for e in entries if is_media(e)]


def photo_folders(root, canceled=lambda: False):
    """Every folder under root (root included) that directly holds photos or videos,
    as (folder, cover file) pairs in natural tree order. Stops early, returning
    what it has, once `canceled()` is true (a newer scan has started)."""
    found = []

    def walk(d, depth):
        if canceled():
            return
        try:
            entries = sorted(os.scandir(d), key=lambda e: natkey(e.name))
        except OSError:
            return
        cover = next((e.path for e in entries if is_media(e)), None)
        if cover:
            found.append((d, cover))
        if depth < MAX_DEPTH:
            for e in entries:
                if is_subdir(e):
                    walk(e.path, depth + 1)

    walk(root, 0)
    return found


# Rotating a photo in the app: degrees clockwise. Saved in the settings, never
# in the file; applied after decoding.
TURNS = (0, 90, 180, 270)
_PIXBUF_TURN = {90: GdkPixbuf.PixbufRotation.CLOCKWISE,
                180: GdkPixbuf.PixbufRotation.UPSIDEDOWN,
                270: GdkPixbuf.PixbufRotation.COUNTERCLOCKWISE}


def turned(size, turn):
    """A (width, height) after turning `turn` degrees."""
    return (size[1], size[0]) if turn in (90, 270) else size


def turn_pixbuf(pb, turn):
    return pb.rotate_simple(_PIXBUF_TURN[turn]) if turn in _PIXBUF_TURN else pb


def texture_turned(tex, turn):
    """A copy of a texture turned `turn` degrees clockwise (thumbnail-sized:
    quick enough for the main thread)."""
    down = Gdk.TextureDownloader.new(tex)
    down.set_format(Gdk.MemoryFormat.R8G8B8A8)
    data, stride = down.download_bytes()
    pb = GdkPixbuf.Pixbuf.new_from_bytes(data, GdkPixbuf.Colorspace.RGB, True, 8,
                                         tex.get_width(), tex.get_height(), stride)
    return to_texture(turn_pixbuf(pb, turn))


def to_texture(pb):
    """A GdkPixbuf as a texture GTK can draw (made off the main thread)."""
    fmt = Gdk.MemoryFormat.R8G8B8A8 if pb.get_has_alpha() else Gdk.MemoryFormat.R8G8B8
    return Gdk.MemoryTexture.new(pb.get_width(), pb.get_height(), fmt,
                                 pb.read_pixel_bytes(), pb.get_rowstride())


# ---------- running ffmpeg / ffprobe, sandboxed ----------
#
# Video files are complex to parse, so the tools that read them run inside a
# bubblewrap sandbox: they see the system's /usr and the one file being read
# (read-only), with no network and no home folder. The only writable place is a
# private, empty /tmp that vanishes with the process (plus bubblewrap's minimal
# /dev). Inside the Flatpak, where bubblewrap can't run, the Flatpak portal gives
# an equivalent sandbox (flatpak-spawn --sandbox). Without either, the tools run
# unsandboxed and a note is printed once.

IN = object()             # stands for the media file in a tool's argument list
_running = set()          # subprocesses in flight, so quitting can stop them
_running_lock = threading.Lock()
_stopping = False
_sandbox = None           # None: not checked yet
_sandbox_lock = threading.Lock()

_SANDBOX_ARGS = [
    "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
    "--ro-bind", "/usr", "/usr",
    "--symlink", "usr/lib64", "/lib64", "--symlink", "usr/lib", "/lib",
    "--symlink", "usr/bin", "/bin", "--symlink", "usr/sbin", "/sbin",
    "--ro-bind", "/etc/ld.so.cache", "/etc/ld.so.cache",
    "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
]


def sandbox_kind():
    """How the tools are sandboxed: "flatpak" (a fresh sandbox from the Flatpak
    portal), "bwrap", or "" (unsandboxed). Checked once."""
    with _sandbox_lock:              # pool workers ask at once: probe only once
        return _sandbox_kind()


def _sandbox_kind():
    global _sandbox
    if _sandbox is None:
        tools = [t for t in (FFMPEG, FFPROBE) if t]
        if IN_FLATPAK and FLATPAK_SPAWN:
            _sandbox = "flatpak"
        elif BWRAP and all(os.path.realpath(t).startswith("/usr/") for t in tools):
            try:
                ok = subprocess.run([BWRAP, *_SANDBOX_ARGS, "/usr/bin/true"],
                                    capture_output=True, timeout=10).returncode == 0
            except (OSError, subprocess.SubprocessError):
                ok = False
            _sandbox = "bwrap" if ok else ""
        else:
            _sandbox = ""
        if not _sandbox and tools:
            print("lightbox: sandbox unavailable; video thumbnails are made "
                  "without it", file=sys.stderr)
    return _sandbox


def run_tool(tool, path, args, timeout, text=False):
    """Run ffmpeg/ffprobe on one media file (IN in `args` marks where it goes).
    Returns stdout, or None if it failed, timed out or the app is quitting."""
    if not tool:
        return None
    kind = sandbox_kind()
    if kind != "bwrap":
        # Absolute, so a file named "-clip.mp4" isn't read as an option.
        path = os.path.abspath(path)
    if kind == "flatpak":
        # A new sandbox of this app: no network, no files but the one video
        # (read-only, at its own path), a clean environment.
        # --watch-bus: when we exit, the portal stops it too.
        # --directory=/: our working folder doesn't exist in its sandbox.
        cmd = [FLATPAK_SPAWN, "--sandbox", "--no-network", "--clear-env", "--watch-bus",
               "--directory=/", f"--sandbox-expose-path-ro={path}", tool,
               *(path if a is IN else a for a in args)]
    elif kind == "bwrap":
        ext = re.sub(r"[^a-z0-9]", "", os.path.splitext(path)[1].lower())[:8]
        inside = f"/in/media.{ext}" if ext else "/in/media"
        cmd = [BWRAP, *_SANDBOX_ARGS, "--ro-bind", path, inside, os.path.realpath(tool),
               *(inside if a is IN else a for a in args)]
    else:
        cmd = [tool, *(path if a is IN else a for a in args)]
    # Started and registered under the lock, so quitting (stop_all) either sees
    # the process and kills it, or happens first and it never starts.
    with _running_lock:
        if _stopping:
            return None
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, text=text, **_SPAWN)
        except OSError:
            return None
        _running.add(proc)
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _stop(proc, grace=1)
        # Not communicate() again: a sandboxed ffmpeg that outlived its launcher
        # can still hold the pipe open, and that would block this worker forever.
        proc.stdout.close()
        return None
    finally:
        with _running_lock:
            _running.discard(proc)
    return None if _stopping or proc.returncode else out


if os.name == "nt":
    # Windows: no console window flashing up for each ffmpeg run. There are no
    # process groups; ffmpeg runs directly (no sandbox), so the process is enough.
    _SPAWN = {"creationflags": subprocess.CREATE_NO_WINDOW}

    def _terminate(proc):
        try:
            proc.terminate()
        except OSError:
            pass

    _kill = _terminate
else:
    # Its own process group, so stopping it reaches bwrap's children too.
    _SPAWN = {"start_new_session": True}

    def _terminate(proc):
        _signal(proc, signal.SIGTERM)

    def _kill(proc):
        _signal(proc, signal.SIGKILL)


def _signal(proc, sig):
    try:
        os.killpg(proc.pid, sig)
    except OSError:
        pass


def _stop(proc, grace):
    """SIGTERM first (flatpak-spawn passes it on to the sandboxed tool, which a
    SIGKILL of flatpak-spawn would leave running), then SIGKILL."""
    _terminate(proc)
    try:
        proc.wait(timeout=grace)
    except subprocess.TimeoutExpired:
        _kill(proc)
        try:
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass


def stop_all():
    """Quitting: stop every ffmpeg/ffprobe still running and start no more."""
    global _stopping
    with _running_lock:
        _stopping = True
        procs = list(_running)
    for proc in procs:
        _terminate(proc)
    deadline = time.monotonic() + 0.5
    for proc in procs:
        try:
            proc.wait(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            _kill(proc)


# ---------- video ----------

def video_duration(path):
    """Length in seconds, or None."""
    out = run_tool(FFPROBE, path, ["-v", "error", "-show_entries", "format=duration",
                                   "-of", "default=nw=1:nk=1", IN], timeout=15, text=True)
    try:
        return float(out.strip()) if out else None
    except ValueError:
        return None


def video_frame(path, duration, width=None, long_side=None):
    """A frame from 10% into the video, rotation applied. Sized for a thumbnail
    by default, or `width` pixels wide; for these ffmpeg's `thumbnail` filter
    picks the best of 24 frames (skipping black or blurry ones). With
    `long_side` (a full still): the frame as is, its longer side capped, never
    enlarged (picking among 24 full-size frames is slow)."""
    if not FFMPEG:
        raise RuntimeError("ffmpeg not found")
    at = duration * 0.1 if duration else 0
    # Thumbnail sized as thumb_scale() says, in even pixels.
    s = (f"max(min(max({THUMB_PX}/iw\\,{THUMB_PX}/ih)\\,{THUMB_LONG}/max(iw\\,ih))"
         f"\\,{THUMB_MIN}/min(iw\\,ih))")
    if long_side:
        vf = (f"scale=w='min(iw\\,{long_side})':h='min(ih\\,{long_side})'"
              f":force_original_aspect_ratio=decrease:force_divisible_by=2")
    else:
        scale = (f"scale={width}:-2" if width else
                 f"scale=w='max(2\\,trunc(iw*{s}/2)*2)':h='max(2\\,trunc(ih*{s}/2)*2)'")
        vf = f"{scale},thumbnail=24"
    out = run_tool(FFMPEG, path,
                   ["-v", "error", "-nostdin", "-ss", f"{at:.3f}", "-i", IN, "-an", "-sn",
                    "-vf", vf,
                    "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"], timeout=30)
    if not out:
        raise RuntimeError("no frame")
    loader = GdkPixbuf.PixbufLoader.new_with_type("png")
    loader.write(out)
    loader.close()
    return loader.get_pixbuf()


def video_size(path):
    """Displayed (width, height), rotation applied, or None."""
    out = run_tool(FFPROBE, path,
                   ["-v", "error", "-select_streams", "v:0", "-show_entries",
                    "stream=width,height:stream_tags=rotate:stream_side_data=rotation",
                    "-of", "json", IN], timeout=15, text=True)
    if not out:
        return None
    try:
        s = json.loads(out)["streams"][0]
        w, h = int(s["width"]), int(s["height"])
        rot = s.get("tags", {}).get("rotate") or next(
            (d["rotation"] for d in s.get("side_data_list", []) if "rotation" in d), 0)
        return (h, w) if abs(int(float(rot))) % 180 == 90 else (w, h)
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return None


# ---------- decoding ----------

def thumb_scale(w, h):
    """Thumbnail scale for a w x h image: short side THUMB_PX, long side at most
    THUMB_LONG, but the short side never below THUMB_MIN (very long images)."""
    s = min(THUMB_PX / min(w, h), THUMB_LONG / max(w, h))
    return max(s, THUMB_MIN / min(w, h))


def is_long(pb):
    """A thumbnail at the THUMB_LONG cap (long screenshot, panorama)."""
    return max(pb.get_width(), pb.get_height()) >= THUMB_LONG - 2


def load_thumb(path, turn=0):
    """Return (texture, video duration in seconds or None), turned `turn`
    degrees. Cached on disk unturned as JPEG (PNG for videos, which carry their
    duration, and for images with transparency); the cache key changes when
    the file changes.
    Long thumbnails are saved as `<key>.2.*`: a long one under the plain name
    was made by an older size rule and is made again."""
    st = os.stat(path)
    key = hashlib.sha1(f"{path}\0{st.st_mtime_ns}\0{st.st_size}".encode()).hexdigest()
    base = os.path.join(CACHE, key)
    for cached in (base + ".2.jpg", base + ".2.png", base + ".jpg", base + ".png"):
        if os.path.exists(cached):
            try:
                pb = GdkPixbuf.Pixbuf.new_from_file(cached)
            except GLib.Error:
                pb = None
            if pb is None or (".2." not in cached and is_long(pb)):
                # Damaged, or made by the old size rule: make it again.
                try:
                    os.remove(cached)
                except OSError:
                    pass
                break
            try:
                os.utime(cached)          # recently used: kept when the cache is trimmed
            except OSError:
                pass
            dur = pb.get_option("tEXt::duration")
            return to_texture(turn_pixbuf(pb, turn)), float(dur) if dur else None
    dur = None
    if is_video(path):
        dur = video_duration(path)
        pb = video_frame(path, dur)
    else:
        _, w, h = GdkPixbuf.Pixbuf.get_file_info(path)
        s = thumb_scale(w, h) if w > 0 and h > 0 else 1   # -1: size unknown, decode as is
        if s < 1:
            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, max(1, round(w * s)),
                                                         max(1, round(h * s)), False)
        else:
            pb = GdkPixbuf.Pixbuf.new_from_file(path)
        pb = pb.apply_embedded_orientation() or pb
    os.makedirs(CACHE, exist_ok=True)
    name = base + ".2" if is_long(pb) else base
    if dur or pb.get_has_alpha():
        cached, kind = name + ".png", "png"
        keys, vals = (["tEXt::duration"], [f"{dur:.3f}"]) if dur else ([], [])
    else:
        cached, kind, keys, vals = name + ".jpg", "jpeg", ["quality"], ["88"]
    tmp = f"{cached}.{threading.get_ident()}.tmp"
    try:
        pb.savev(tmp, kind, keys, vals)
        os.replace(tmp, cached)
        _wrote(os.path.getsize(cached))
    except (GLib.Error, OSError):
        try:
            os.remove(tmp)
        except OSError:
            pass
    return to_texture(turn_pixbuf(pb, turn)), dur


_written = 0                  # thumbnail bytes written since the cache was last trimmed
_written_lock = threading.Lock()


def _wrote(size):
    """Count new cache bytes; every THUMB_DISK/10 of them, trim the cache, so a
    long session can't grow it far past THUMB_DISK. Runs on the thumbnail
    worker that crossed the mark."""
    global _written
    with _written_lock:
        _written += size
        if _written < THUMB_DISK // 10:
            return
        _written = 0
    trim_cache(THUMB_DISK)


_trim_lock = threading.Lock()


def trim_cache(limit):
    """Keep the thumbnail cache under `limit` bytes, dropping the least recently
    used first (down to 80%), plus leftovers from interrupted writes. Returns at
    once if a trim is already running."""
    if not _trim_lock.acquire(blocking=False):
        return
    try:
        _trim(limit)
    finally:
        _trim_lock.release()


def _trim(limit):
    try:
        entries = list(os.scandir(CACHE))
    except OSError:
        return
    files, total, now = [], 0, time.time()
    for e in entries:
        try:
            st = e.stat()
        except OSError:
            continue
        if e.name.endswith(".tmp"):
            if now - st.st_mtime > 3600:
                try:
                    os.remove(e.path)
                except OSError:
                    pass
            continue
        files.append((st.st_mtime, st.st_size, e.path))
        total += st.st_size
    if total <= limit:
        return
    for _mtime, size, p in sorted(files):
        try:
            os.remove(p)
        except OSError:
            continue
        total -= size
        if total <= limit * 0.8:
            break


def cache_size():
    """Bytes the thumbnail cache takes on disk."""
    try:
        entries = list(os.scandir(CACHE))
    except OSError:
        return 0
    total = 0
    for e in entries:
        try:
            total += e.stat().st_size
        except OSError:
            pass
    return total


def purge_cache():
    """Delete every cached thumbnail (Settings > Storage > Clear). Waits for a
    trim under way. A thumbnail written during the purge is kept."""
    with _trim_lock:
        try:
            entries = list(os.scandir(CACHE))
        except OSError:
            return
        for e in entries:
            try:
                os.remove(e.path)
            except OSError:
                pass


def load_full(path, turn=0):
    """The single view's image, its longer side at most FULL_CAP, turned `turn`
    degrees. A video (in the no-playback build) gives a still frame."""
    if is_video(path):
        return to_texture(video_frame(path, video_duration(path), long_side=FULL_CAP))
    _, w, h = GdkPixbuf.Pixbuf.get_file_info(path)
    if w and h and max(w, h) > FULL_CAP:
        s = FULL_CAP / max(w, h)
        pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, max(1, round(w * s)),
                                                     max(1, round(h * s)), True)
    else:
        pb = GdkPixbuf.Pixbuf.new_from_file(path)
    pb = pb.apply_embedded_orientation() or pb
    return to_texture(turn_pixbuf(pb, turn))


def feed_width_cap(size):
    """The widest a feed image decodes: never enlarged, and at most
    FEED_MAX_PIXELS in all (a very tall image)."""
    w, h = size
    return max(1, min(w, int((FEED_MAX_PIXELS * w / h) ** 0.5)))


def load_feed(path, want_w, size, duration=None, turn=0):
    """Decode a photo (or a video's frame) `want_w` pixels wide, never enlarged,
    cut into horizontal slices at most SLICE_PX tall so very long images keep
    full sharpness. `size` is the displayed (oriented and turned) size;
    `duration`, a video's length if known; `turn`, the photo's turn in the app.
    Returns (width, [(texture, height)])."""
    w, h = size
    tw = max(1, min(want_w, feed_width_cap(size)))
    th = max(1, round(h * tw / w))
    if is_video(path):
        pb = video_frame(path, duration or video_duration(path), width=tw - tw % 2 or 2)
    else:
        ow, oh = turned((w, h), turn)                     # before the app's turn
        dw, dh = turned((tw, th), turn)
        _, sw, sh = GdkPixbuf.Pixbuf.get_file_info(path)
        rotated = sw != sh and (sw > sh) != (ow > oh)    # stored sideways (EXIF)
        pw, ph = (dh, dw) if rotated else (dw, dh)
        if (pw, ph) == (sw, sh):
            pb = GdkPixbuf.Pixbuf.new_from_file(path)
        else:
            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, pw, ph, False)
        pb = turn_pixbuf(pb.apply_embedded_orientation() or pb, turn)
    width, height = pb.get_width(), pb.get_height()
    # Each slice is a view into the image's pixels (no per-slice copy).
    pixels, stride = pb.read_pixel_bytes(), pb.get_rowstride()
    alpha = pb.get_has_alpha()
    fmt = Gdk.MemoryFormat.R8G8B8A8 if alpha else Gdk.MemoryFormat.R8G8B8
    row_len = width * (4 if alpha else 3)          # the last row has no padding
    slices = []
    for y in range(0, height, SLICE_PX):
        rows = min(SLICE_PX, height - y)
        part = GLib.Bytes.new_from_bytes(pixels, y * stride, (rows - 1) * stride + row_len)
        slices.append((Gdk.MemoryTexture.new(width, rows, fmt, part, stride), rows))
    return width, slices


# ---------- shape and EXIF ----------

def _jpeg_exif(path):
    """A JPEG's EXIF block as (TIFF bytes, byte order), from the first 256 KB
    of the file; None if it has none."""
    try:
        with open(path, "rb") as f:
            data = f.read(256 * 1024)
    except OSError:
        return None
    if data[:2] != b"\xff\xd8":
        return None
    i = 2
    while i + 4 <= len(data) and data[i] == 0xFF:
        marker = data[i + 1]
        if marker == 0xFF:                 # fill byte before a marker
            i += 1
            continue
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            i += 2                         # TEM / RSTn: no length field
            continue
        size = struct.unpack(">H", data[i + 2:i + 4])[0]
        if marker == 0xE1 and data[i + 4:i + 10] == b"Exif\0\0":
            tiff = data[i + 10:i + 2 + size]
            return tiff, "<" if tiff[:2] == b"II" else ">"
        if marker in (0xDA, 0xD9):
            break
        i += 2 + size
    return None


def _ifd_entries(tiff, end, ifd):
    """{tag: (type, count, the 4 value/offset bytes)} of one EXIF directory. A
    directory cut short (damaged EXIF) gives the entries that are there."""
    out = {}
    try:
        count = struct.unpack(end + "H", tiff[ifd:ifd + 2])[0]
    except struct.error:
        return out
    for n in range(count):
        e = ifd + 2 + n * 12
        if e + 12 > len(tiff):
            break
        tag, typ, count = struct.unpack(end + "HHI", tiff[e:e + 8])
        out[tag] = (typ, count, tiff[e + 8:e + 12])
    return out


def jpeg_orientation(path):
    """EXIF orientation (1-8) of a JPEG, read from its header only."""
    exif = _jpeg_exif(path)
    if exif:
        tiff, end = exif
        try:
            entry = _ifd_entries(tiff, end, struct.unpack(end + "I", tiff[4:8])[0]).get(0x0112)
            if entry:
                return struct.unpack(end + "H", entry[2][:2])[0]
        except struct.error:
            pass
    return 1


def photo_taken(path):
    """When a JPEG was taken (EXIF DateTimeOriginal, else DateTimeDigitized), as
    seconds since the epoch in local time; None if it has neither."""
    if not path.lower().endswith((".jpg", ".jpeg")):
        return None
    exif = _jpeg_exif(path)
    if not exif:
        return None
    tiff, end = exif
    try:
        ifd0 = _ifd_entries(tiff, end, struct.unpack(end + "I", tiff[4:8])[0])
        if 0x8769 not in ifd0:                    # no Exif sub-directory
            return None
        sub = _ifd_entries(tiff, end, struct.unpack(end + "I", ifd0[0x8769][2])[0])
        for tag in (0x9003, 0x9004):
            entry = sub.get(tag)
            if not entry or entry[0] != 2 or entry[1] < 19:   # ASCII "YYYY:MM:DD HH:MM:SS"
                continue
            at = struct.unpack(end + "I", entry[2])[0]
            text = tiff[at:at + 19].decode("ascii", "replace")
            try:
                when = time.strptime(text, "%Y:%m:%d %H:%M:%S")
            except ValueError:                     # blank or "0000:00:00 ..."
                continue
            return time.mktime(when)
    except (struct.error, OverflowError):
        pass
    return None


def media_size(path):
    """Displayed (width, height) of a photo or video, orientation applied."""
    if is_video(path):
        return video_size(path)
    try:
        _, w, h = GdkPixbuf.Pixbuf.get_file_info(path)
    except GLib.Error:
        return None
    if w <= 0 or h <= 0:                  # -1 x -1: a file it can't read
        return None
    if path.lower().endswith((".jpg", ".jpeg")) and jpeg_orientation(path) in (5, 6, 7, 8):
        w, h = h, w
    return w, h
