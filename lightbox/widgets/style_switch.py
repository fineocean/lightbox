import weakref

from gi.repository import Adw, Gdk, Graphene, Gsk, Gtk


class StyleSwitch(Gtk.Box):
    """The mosaic button's content: one icon per style (mosaic, grid). While the
    mosaic shows, a rounded highlight sits behind the style in use and slides
    to the other icon when the style changes."""

    def __init__(self):
        super().__init__(css_classes=["mosaic-styles"])
        self.chips = []
        self.open = False
        self.pos = 0.0                    # 0: under the first icon, 1: the second
        self.color = Gdk.RGBA()
        self.color.parse("rgba(255,255,255,0.14)")
        # The callback holds this widget weakly: a bound method would make a
        # widget -> animation -> callback -> widget cycle GC can't see through.
        me = weakref.ref(self)

        def step(value):
            switch = me()
            if switch is not None:
                switch._step(value)
        self.anim = Adw.TimedAnimation.new(self, 0, 1, 220,
                                           Adw.CallbackAnimationTarget.new(step))
        self.anim.set_easing(Adw.Easing.EASE_OUT_CUBIC)

    def _step(self, value):
        self.pos = value
        self.queue_draw()

    def set_state(self, is_open, index):
        """Put the highlight under icon `index`: it slides there if already
        showing, else jumps."""
        if is_open and self.open and index != self.anim.get_value_to():
            self.anim.pause()
            self.anim.set_value_from(self.pos)
            self.anim.set_value_to(index)
            self.anim.play()
        elif not (is_open and self.open):
            self.anim.pause()
            self.anim.set_value_to(index)
            self.pos = index
        self.open = is_open
        self.queue_draw()

    def do_snapshot(self, snapshot):
        if self.open and self.chips:
            spots = []
            for chip in self.chips:
                ok, r = chip.compute_bounds(self)
                spots.append(r if ok and r.get_width() > 0 else None)
            a = spots[0]
            b = spots[1] if len(spots) > 1 and spots[1] else a
            if a:
                t = self.pos
                lerp = lambda p, q: p + (q - p) * t
                rect = Graphene.Rect().init(lerp(a.get_x(), b.get_x()), lerp(a.get_y(), b.get_y()),
                                            lerp(a.get_width(), b.get_width()),
                                            lerp(a.get_height(), b.get_height()))
                rounded = Gsk.RoundedRect()
                rounded.init_from_rect(rect, 6)
                snapshot.push_rounded_clip(rounded)
                snapshot.append_color(self.color, rect)
                snapshot.pop()
        child = self.get_first_child()
        while child:
            self.snapshot_child(child, snapshot)
            child = child.get_next_sibling()
