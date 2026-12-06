import os

from gi.repository import Gdk, Gtk, Pango

from ..constants import DESCRIPTION_MAX, FAVORITES, FOLDER_THUMB_PX, TITLE_MAX
from ..util import SEPS, basename, pretty
from .thumbs import FixedThumb


class InlineEdit:
    """Editing a widget's title ("name") or description ("detail") line in
    place: the line's label (self.name / self.detail) gives way to a field.
    Used by the sidebar's folder rows and the folder view's strips."""

    editing = None                       # while editing: (line, on_save)

    def make_editor(self, line, placeholder, css, max_chars):
        """The field that replaces a line while it is edited, at most
        `max_chars` long. Enter or clicking away saves; Esc cancels."""
        entry = Gtk.Entry(placeholder_text=placeholder, visible=False, css_classes=[css],
                          max_length=max_chars)
        entry.connect("activate", lambda _e: self.finish_edit(True))
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, kv, *_a:
                     kv == Gdk.KEY_Escape and (self.finish_edit(False) or True))
        entry.add_controller(keys)
        focus = Gtk.EventControllerFocus()
        # Clicking away saves this field's edit only: focus leaving a closed
        # field must not end the other line's edit.
        focus.connect("leave", lambda _c: self.is_editing(line) and self.finish_edit(True))
        entry.add_controller(focus)
        setattr(self, line + "_editor", entry)
        return entry

    def is_editing(self, line):
        return self.editing is not None and self.editing[0] == line

    def start_edit(self, line, on_save):
        """Turn a line ("name" or "detail") into a field; on_save gets the text."""
        if self.editing is not None:
            return
        self.editing = (line, on_save)
        label, entry = getattr(self, line), getattr(self, line + "_editor")
        entry.set_text(label.get_label())
        label.set_visible(False)
        entry.set_visible(True)
        entry.grab_focus_without_selecting()
        entry.select_region(0, -1)                # all selected: typing replaces it
        self.edit_started(line)

    def finish_edit(self, save):
        if self.editing is None:
            return
        (line, on_save), self.editing = self.editing, None
        entry = getattr(self, line + "_editor")
        text = entry.get_text()
        entry.set_visible(False)                  # its focus-leave finds no edit: no second save
        self.edit_ended(line)
        if save:
            on_save(text)

    def edit_started(self, line):
        pass

    def edit_ended(self, line):
        getattr(self, line).set_visible(True)


class FolderRow(Gtk.Button, InlineEdit):
    """A sidebar folder row: cover thumbnail, title, optional description, and
    a pin mark if pinned. Title and description are editable in place."""

    def __init__(self, path, cover, root, pinned):
        if path == FAVORITES:
            tip = f"Favorite photos in {basename(root)}"
        else:
            rel = os.path.relpath(path, root)
            tip = basename(root) if rel == "." else rel
        super().__init__(css_classes=["folder-row"], tooltip_text=tip)
        self.path, self.cover = path, cover
        self.pinned = pinned
        box = Gtk.Box(spacing=12)
        self.pic = FixedThumb(FOLDER_THUMB_PX)
        self.pic.set_valign(Gtk.Align.CENTER)
        box.append(self.pic)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True,
                       valign=Gtk.Align.CENTER)
        # The title: the folder's name unless renamed in the app.
        self.name = Gtk.Label(label=basename(path), xalign=0,
                              ellipsize=Pango.EllipsizeMode.END, css_classes=["name"])
        text.append(self.name)
        text.append(self.make_editor("name", basename(path), "name-edit", TITLE_MAX))
        # The description (up to two lines). Hidden while empty, so the title
        # alone is centered beside the cover.
        self.detail = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, wrap=True,
                                wrap_mode=Pango.WrapMode.WORD_CHAR, lines=2,
                                css_classes=["detail"], visible=False)
        text.append(self.detail)
        text.append(self.make_editor("detail", "Add a description", "detail-edit",
                                     DESCRIPTION_MAX))
        box.append(text)
        if pinned:
            box.append(Gtk.Image(icon_name="view-pin-symbolic", pixel_size=12,
                                 valign=Gtk.Align.START, margin_top=6, css_classes=["pin-mark"]))
        self.set_child(box)

    def set_title(self, text):
        self.name.set_label(text)

    def set_detail(self, text):
        self.detail.set_label(text or "")
        self.detail.set_visible(bool(text) and not self.is_editing("detail"))

    def edit_ended(self, line):
        # No description: its line stays hidden so the title is centered.
        label = getattr(self, line)
        label.set_visible(line == "name" or bool(label.get_label()))


class RootRow(Gtk.ListBoxRow):
    """A root in the folder picker: name, parent path, a check if current,
    and a remove button."""

    def __init__(self, path, current, on_remove):
        super().__init__(css_classes=["root-row"], tooltip_text=path)
        self.path = path
        box = Gtk.Box(spacing=12, margin_top=4, margin_bottom=4, margin_start=4)
        box.append(Gtk.Image(icon_name="object-select-symbolic", opacity=1 if current else 0))
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
        text.append(Gtk.Label(label=basename(path), xalign=0, ellipsize=Pango.EllipsizeMode.END))
        text.append(Gtk.Label(label=pretty(os.path.dirname(path.rstrip(SEPS))), xalign=0,
                              ellipsize=Pango.EllipsizeMode.START,
                              css_classes=["dim-label", "path"]))
        box.append(text)
        remove = Gtk.Button(icon_name="window-close-symbolic", valign=Gtk.Align.CENTER,
                            tooltip_text="Remove From Lightbox",
                            css_classes=["flat", "circular", "dim-label"])
        remove.connect("clicked", lambda *_: on_remove(path))
        box.append(remove)
        self.set_child(box)
