import os
import re
from collections import OrderedDict

from .constants import HOME


def natkey(s):
    """Sort key that orders numbers by value: img2 before img10."""
    # isdecimal, not isdigit: "²" is a digit int() can't read.
    return [int(t) if t.isdecimal() else t for t in re.split(r"(\d+)", s.casefold())]


def fmt_duration(seconds):
    s = int(round(seconds))
    h, m, s = s // 3600, s // 60 % 60, s % 60
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


# Path separators: "/" on Linux and macOS; "\" and "/" on Windows.
SEPS = os.sep + (os.altsep or "")


def pretty(path):
    """The path with the home folder shown as ~."""
    return "~" + path[len(HOME):] if path == HOME or inside(path, HOME) else path


def basename(path):
    return os.path.basename(path.rstrip(SEPS)) or path


def inside(path, root):
    """Is `path` the folder `root` or somewhere under it?"""
    base = root.rstrip(SEPS)
    return path == root or any(path.startswith(base + s) for s in SEPS)


class LRU(OrderedDict):
    """Least-recently-used cache. `limit` counts entries, or, with `weigh`,
    the total weight (e.g. bytes) of the entries kept."""

    def __init__(self, limit, weigh=None):
        super().__init__()
        self.limit = limit
        self.weigh = weigh or (lambda _v: 1)
        self.total = 0

    def get(self, key, default=None):
        if key in self:
            self.move_to_end(key)
            return self[key]
        return default

    def put(self, key, value):
        if key in self:
            self.total -= self.weigh(self[key])
        self[key] = value
        self.total += self.weigh(value)
        self.move_to_end(key)
        while self.total > self.limit and len(self) > 1:
            _k, old = self.popitem(last=False)
            self.total -= self.weigh(old)

    def drop(self, key):
        if key in self:
            self.total -= self.weigh(self.pop(key))

    def clear(self):
        super().clear()
        self.total = 0


def texture_bytes(tex):
    """Memory a texture takes (4 bytes per pixel): the weight for LRU caches."""
    return tex.get_width() * tex.get_height() * 4
