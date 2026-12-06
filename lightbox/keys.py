"""Keyboard shortcuts: each action, its default keys, and the keys you set
(Main Menu > Keyboard Shortcuts, saved as config["keys"]). Keys are GTK
accelerator names ("r", "<Shift>r", "<Control>o"). An action can have several
keys, or none.

Escape and Space are fixed (see FIXED) and can't be assigned."""

from gi.repository import Gdk, Gtk

from .constants import PLAYBACK

# (section, ((action, what it does, default keys), ...))
ACTIONS = (
    ("Views", (
        ("view-single", "Single view", ("1",)),
        ("view-mosaic", "Mosaic view (again: switch to grid)", ("2",)),
        ("view-feed", "Feed view", ("3",)),
        ("sidebar", "Cycle sidebar and folder view", ("s", "F9")),
        ("fullscreen", "Fullscreen", ("f", "F11")),
    )),
    ("Photos", (
        ("previous", "Previous photo (single view)", ("Left", "Page_Up")),
        ("next", "Next photo (single view)", ("Right", "Page_Down")),
        ("first", "First photo (single view)", ("Home",)),
        ("last", "Last photo (single view)", ("End",)),
        ("zoom-in", "Zoom in, or bigger photos in the mosaic and grid", ("plus", "equal")),
        ("zoom-out", "Zoom out, or smaller photos in the mosaic and grid", ("minus", "underscore")),
        ("zoom-reset", "Fit, or default photo size in the mosaic and grid", ("0",)),
        ("rotate-right", "Rotate right (single view)", ("r",)),
        ("rotate-left", "Rotate left (single view)", ("<Shift>r",)),
        ("favorite", "Favorite or unfavorite (single view)", ("l",)),
    )),
    *((("Videos", (
        ("mute", "Mute or unmute a video (single view)", ("m",)),
    )),) if PLAYBACK else ()),
    ("Folders", (
        ("refresh", "Rescan folders and reload edited photos", ("F5", "<Control>r")),
        ("add-folder", "Add a folder", ("<Control>o",)),
    )),
    ("General", (
        ("settings", "Settings", ("<Control>comma",)),
        ("shortcuts", "Keyboard shortcuts", ("<Control>question",)),
    )),
)
MAX_KEYS = 4          # keys one action can have
DEFAULTS = {action: keys for _s, items in ACTIONS for action, _w, keys in items}
NAMES = {action: what for _s, items in ACTIONS for action, what, _k in items}

# Fixed keys: shown in the shortcuts list, never reassigned.
FIXED = (
    ("Leave fullscreen, or cycle sidebar and folder view", "Escape"),
    ("Play or pause a video, or next photo", "space") if PLAYBACK else
    ("Open a video in the video player, or next photo", "space"),
    *(() if PLAYBACK else (("Open a video in the video player", "Return"),)),
)
RESERVED = {(Gdk.KEY_Escape, 0), (Gdk.KEY_space, 0)} | (
    set() if PLAYBACK else {(Gdk.KEY_Return, 0)})

MODS = (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK
        | Gdk.ModifierType.SHIFT_MASK | Gdk.ModifierType.SUPER_MASK)
# The keypad's keys count as the main keyboard's.
KEYPAD = {Gdk.KEY_KP_0: Gdk.KEY_0, Gdk.KEY_KP_1: Gdk.KEY_1, Gdk.KEY_KP_2: Gdk.KEY_2,
          Gdk.KEY_KP_3: Gdk.KEY_3, Gdk.KEY_KP_4: Gdk.KEY_4, Gdk.KEY_KP_5: Gdk.KEY_5,
          Gdk.KEY_KP_6: Gdk.KEY_6, Gdk.KEY_KP_7: Gdk.KEY_7, Gdk.KEY_KP_8: Gdk.KEY_8,
          Gdk.KEY_KP_9: Gdk.KEY_9, Gdk.KEY_KP_Add: Gdk.KEY_plus,
          Gdk.KEY_KP_Subtract: Gdk.KEY_minus, Gdk.KEY_KP_Enter: Gdk.KEY_Return,
          Gdk.KEY_KP_Left: Gdk.KEY_Left, Gdk.KEY_KP_Right: Gdk.KEY_Right,
          Gdk.KEY_KP_Home: Gdk.KEY_Home, Gdk.KEY_KP_End: Gdk.KEY_End,
          Gdk.KEY_KP_Page_Up: Gdk.KEY_Page_Up, Gdk.KEY_KP_Page_Down: Gdk.KEY_Page_Down}
MODIFIER_KEYS = {Gdk.KEY_Shift_L, Gdk.KEY_Shift_R, Gdk.KEY_Control_L, Gdk.KEY_Control_R,
                 Gdk.KEY_Alt_L, Gdk.KEY_Alt_R, Gdk.KEY_Super_L, Gdk.KEY_Super_R,
                 Gdk.KEY_Meta_L, Gdk.KEY_Meta_R, Gdk.KEY_ISO_Level3_Shift,
                 Gdk.KEY_Caps_Lock, Gdk.KEY_Num_Lock}


def normalize(keyval, state):
    """A key press as (key, modifiers): lower case, keypad as the main keys."""
    keyval = KEYPAD.get(keyval, keyval)
    return Gdk.keyval_to_lower(keyval), int(state & MODS)


def parse(accel):
    """An accelerator name as (key, modifiers), or None if it isn't one."""
    ok, keyval, mods = Gtk.accelerator_parse(accel)
    if not ok or not keyval:
        return None
    return normalize(keyval, mods)


def name_of(keyval, state):
    """The accelerator name a key press is stored as."""
    key, mods = normalize(keyval, state)
    return Gtk.accelerator_name(key, Gdk.ModifierType(mods))


def label(accel):
    """How a key is written for people: "R", "Shift+R", "Ctrl+O"."""
    p = parse(accel)
    return Gtk.accelerator_get_label(p[0], Gdk.ModifierType(p[1])) if p else accel


def keys_of(config, action):
    """The keys of `action`: yours if you changed them, else the defaults."""
    return tuple(config["keys"].get(action, DEFAULTS[action]))


def keymap(config):
    """{(key, modifiers): action} for every key in use."""
    out = {}
    for action in DEFAULTS:
        for accel in keys_of(config, action):
            p = parse(accel)
            if p is not None:
                out.setdefault(p, action)
    return out


def lookup(table, keyval, state):
    """The action for a key press, or None. A symbol typed with Shift ("?",
    "+") also matches its key written without Shift ("<Control>question")."""
    key, mods = normalize(keyval, state)
    action = table.get((key, mods))
    if (action is None and mods & Gdk.ModifierType.SHIFT_MASK
            and Gdk.keyval_to_upper(key) == key):       # a symbol, not a letter
        action = table.get((key, mods & ~int(Gdk.ModifierType.SHIFT_MASK)))
    return action


def hint(config, action):
    """The first key of `action` for a tooltip, as " (R)", or "" if none."""
    keys = keys_of(config, action)
    return f" ({label(keys[0])})" if keys else ""
