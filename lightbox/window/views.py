"""Opening a folder, and switching between the single, mosaic and feed views."""

from gi.repository import GLib, Gtk

from ..config import save_config
from ..constants import FAVORITES, HEART_OUTLINE_ICON, LAYOUTS, MOSAIC_ICON, MOSAIC_STYLES, SAVE_DELAY_MS
from ..widgets import StyleSwitch


class ViewsMixin:
    @property
    def current(self):
        return self.images[self.index] if 0 <= self.index < len(self.images) else None

    def show_folder(self, path, photo=None, open_view=False):
        """Make `path` the current folder. The folder view stays open unless
        `open_view`, which opens the folder in its own view."""
        stay = self.overview and not open_view
        if self.cur and self.cur != path:
            self.note_place()              # the place in the folder being left
            self.mosaic_restore = None     # restores under way were for that folder
            self.feed_focus = None
            self.feed_anchor = None
        if self.cur in self.folder_tiles:
            self.folder_tiles[self.cur].remove_css_class("current")
        self.cur = path
        if path in self.folder_tiles:
            self.folder_tiles[path].add_css_class("current")
        fav = path == FAVORITES                # what its "no photos" page says
        self.empty_page.set_icon_name(HEART_OUTLINE_ICON if fav else "image-x-generic-symbolic")
        self.empty_page.set_title("No Favorites Yet" if fav else "No Photos")
        self.empty_page.set_description("Click the heart on a photo to add it here."
                                        if fav else "This folder has no photos.")

        self.images = self.sorted_media(path) if path else []
        # The folder's mosaic style, else the one in use.
        self.config["mosaic_style"] = self.config["mosaic_styles"].get(path, self.config["mosaic_style"])
        self.show_mosaic_style()
        self.show_sort(path)
        self.image_pos = {p: i for i, p in enumerate(self.images)}
        self.index = -1
        items = ["", *self.images, ""] if self.images else []
        self.store.splice(0, self.store.get_n_items(), [Gtk.StringObject.new(p) for p in items])
        self.rows.remove_all()
        self.feed_store.remove_all()
        self.mosaic_gen += 1               # a measuring pass under way is for the old list
        if self.images:
            if photo is None:              # the photo you were on in this folder
                photo = self.path_in(self.config["places"].get(path, {}).get("photo"))
            start = self.images.index(photo) if photo in self.images else 0
            self.select_index(start, center=False)
            self.center_strip(start, animate=False)
            # The folder's view, else the one showing now.
            if not stay:
                self.set_layout(self.config["folder_layouts"].get(path, self.config["layout"]),
                                remember=False)
        else:
            self.picture.set_paintable(None)
            self.stop_video()
            if not stay:
                if self.end_overview():        # leaving the folder view for this empty folder
                    self.layout_remember = False
                    self.layout_switch.set_active_name(self.config["layout"])
                    save_config(self.config)
                self.heading.set_title(self.folder_title(path) if path else "")
                self.heading.set_subtitle("")
                self.stack.set_visible_child_name("empty" if self.root else "welcome")
            if self.root:
                self.save_place()

    def save_place(self):
        """Remember where you are. Browsing changes this many times a second, so
        the file is written at most once per SAVE_DELAY_MS, and at quit."""
        self.config.update(root=self.root, cur=self.cur, photo=self.current)
        if self.cur and self.current:
            self.places_of(self.cur)["photo"] = self.place_key(self.current)
        if not self.place_save_id:
            self.place_save_id = GLib.timeout_add(SAVE_DELAY_MS, self.flush_place)

    def flush_place(self):
        if self.place_save_id:
            GLib.source_remove(self.place_save_id)
            self.place_save_id = 0
        save_config(self.config)
        return False

    # ----- layouts -----

    @property
    def layout(self):
        return self.config["layout"]

    @property
    def mosaic_mode(self):
        return self.layout == "mosaic"

    def set_layout(self, name, remember=True):
        """Switch view. `remember`: the user picked it (layout switch or a
        shortcut), so the folder reopens in it. "folders" is the folder view
        (overview.py)."""
        if name == "folders":
            self.enter_overview()
            return
        if name not in LAYOUTS:
            return
        if self.layout_switch.get_active_name() != name:
            self.layout_remember = remember
            self.layout_switch.set_active_name(name)   # re-enters via notify
            return
        changed = left_overview = self.end_overview()
        # Picking the view already showing leaves it alone: rebuilding would
        # flash the tiles and lose the scroll.
        showing = self.config["layout"] == name and not left_overview and self.images and (
            self.stack.get_visible_child_name() == "photo" if name == "single" else
            self.stack.get_visible_child_name() == name
            and (self.rows if name == "mosaic" else self.feed_store).get_n_items() > 0)
        if remember and self.cur and self.config["folder_layouts"].get(self.cur) != name:
            self.config["folder_layouts"][self.cur] = name
            changed = True
        if self.config["layout"] != name:
            self.note_place()              # the place in the view being left
            self.config["layout"] = name
            changed = True
        if changed:
            save_config(self.config)      # one write for both
        if showing:
            return
        if name != "single" and self.drop_unfavorited():
            return                         # none left: its empty page shows
        # Hidden views drop their tiles and decoded images.
        if name != "mosaic":
            self.rows.remove_all()
        if name != "feed":
            self.feed_store.remove_all()
        if not self.images:
            if left_overview:              # from the folder view to a folder with no photos
                self.heading.set_title(self.folder_title(self.cur) if self.cur else "")
                self.heading.set_subtitle("")
                self.stack.set_visible_child_name("empty" if self.root else "welcome")
            return
        # Back from the folder view to the view still built under it: keep it,
        # since rebuilding would stutter the sidebar's narrowing.
        kept = (left_overview and self.stack.get_visible_child_name() == name
                and (self.rows if name == "mosaic" else self.feed_store).get_n_items() > 0)
        if name in ("mosaic", "feed"):
            self.stop_video()
            self.heading.set_title(self.folder_title(self.cur))
            self.heading.set_subtitle("")
            self.stack.set_visible_child_name(name)
            if not kept:
                self.build_mosaic()      # measures shapes, then lays out this view
        else:
            self.mosaic_gen += 1
            self.stack.set_visible_child_name("photo")
            self.center_strip(self.index, animate=False)
            self.present_current()

    # ----- the mosaic view's two styles: justified rows, or a square grid -----

    def mosaic_style_switch(self):
        """The mosaic button's content: its icon, plus the grid icon, slid out
        while the mosaic shows. Then clicking either icon picks that style."""
        box = self.style_box = StyleSwitch()
        self.style_chips = {}
        for name, icon in (("mosaic", MOSAIC_ICON), ("grid", "view-grid-symbolic")):
            # Tooltip (with the key): keys_changed.
            chip = Gtk.Image(icon_name=icon, css_classes=["style-chip"])
            # Captured before the switch's button sees it. With the mosaic not
            # showing, the click goes on to the button, which opens the mosaic.
            click = Gtk.GestureClick(propagation_phase=Gtk.PropagationPhase.CAPTURE)
            click.connect("pressed", self.on_style_pressed)
            click.connect("released", lambda *_a, n=name: self.set_mosaic_style(n))
            chip.add_controller(click)
            self.style_chips[name] = chip
        box.append(self.style_chips["mosaic"])
        self.grid_reveal = Gtk.Revealer(child=self.style_chips["grid"], transition_duration=200,
                                        transition_type=Gtk.RevealerTransitionType.SLIDE_RIGHT)
        box.append(self.grid_reveal)
        box.chips = [self.style_chips[n] for n in MOSAIC_STYLES]
        return box

    def on_style_pressed(self, gesture, *_a):
        if self.layout_switch.get_active_name() == "mosaic" and not self.overview:
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        else:
            gesture.set_state(Gtk.EventSequenceState.DENIED)

    def show_mosaic_style(self):
        """Slide the grid icon out while the mosaic shows; mark the style in use."""
        shown = self.layout_switch.get_active_name() == "mosaic"
        self.grid_reveal.set_reveal_child(shown)
        (self.style_box.add_css_class if shown else self.style_box.remove_css_class)("open")
        self.style_box.set_state(shown, MOSAIC_STYLES.index(self.config["mosaic_style"]))
        for name, chip in self.style_chips.items():
            (chip.add_css_class if shown and name == self.config["mosaic_style"]
             else chip.remove_css_class)("chosen")

    def set_mosaic_style(self, name, remember=True):
        if name not in MOSAIC_STYLES:
            return
        changed = self.config["mosaic_style"] != name
        self.config["mosaic_style"] = name
        if remember and self.cur:
            changed |= self.config["mosaic_styles"].get(self.cur) != name
            self.config["mosaic_styles"][self.cur] = name
        self.show_mosaic_style()
        if not changed:
            return
        save_config(self.config)
        if self.mosaic_mode and not self.overview and self.rows.get_n_items():
            self.layout_mosaic(focus=self.top_visible_path())

    def open_single(self, path):
        if path in self.images:
            i = self.images.index(path)
            self.select_index(i, center=False)
            self.center_strip(i, animate=False)
            self.set_layout("single", remember=False)   # opening a photo is not a view choice

    def on_layout_switched(self, group, _pspec):
        remember, self.layout_remember = self.layout_remember, True
        self.set_layout(group.get_active_name(), remember)
