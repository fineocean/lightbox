"""Popup menus: right-click menus, and keeping track of which menus are open.

A popup can only open on top of the topmost one: opened while another menu is
still up, it never shows but still counts as open and swallows every click in
the window (hover and keys still work). So our own menus open via show_popover,
which closes any other menu first."""

from gi.repository import Gdk, GLib, Gtk


class MenusMixin:
    def setup_menus(self):
        self.open_popovers = set()       # our right-click menus that are up

    def popup_menu(self, menu, widget, x, y):
        """A right-click menu (`menu`, a Gio.Menu) at point x, y of `widget`."""
        pop = Gtk.PopoverMenu(menu_model=menu, has_arrow=False, halign=Gtk.Align.START)
        pop.set_parent(widget)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        pop.set_pointing_to(rect)
        pop.connect("closed", lambda p: GLib.idle_add(p.unparent))
        self.show_popover(pop)

    def show_popover(self, pop):
        """Pop up one of our popovers: close every other menu first, and close
        this one if it still isn't shown 250 ms later."""
        for other in list(self.open_popovers):
            if other is not pop:
                other.popdown()
        for button in self.menu_buttons():
            button.popdown()
        self.open_popovers.add(pop)
        pop.connect("closed", lambda p: self.open_popovers.discard(p))
        pop.popup()

        def check():
            if pop.get_visible() and not pop.get_mapped():
                pop.popdown()
            return False
        GLib.timeout_add(250, check)

    def menu_buttons(self):
        """The header's menu buttons (main menu, sort, folder picker)."""
        return (self.menu_btn, self.sort_btn, self.picker)

    def menu_open(self):
        """Is any menu up (ours, or a header button's)? A menu whose row was
        rebuilt under it may never report "closed": it is forgotten once hidden."""
        self.open_popovers = {p for p in self.open_popovers if p.get_visible()}
        return bool(self.open_popovers) or any(b.get_active() for b in self.menu_buttons())
