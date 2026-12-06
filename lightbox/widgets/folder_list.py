from gi.repository import GLib, Graphene, Gsk, Gtk

LIFT_AFTER_PX = 6      # how far the pointer moves before a press becomes a drag
EASE = 0.3             # each frame, rows move this fraction of the way to their spot
EDGE_PX = 50           # holding a row this close to the visible edge scrolls the list
SCROLL_PX = 14         # ...by up to this much per frame


class FolderList(Gtk.Widget):
    """The sidebar's folder rows, stacked top to bottom. Dragging a row lifts
    it (drawn above the others) and it follows the pointer while the other rows
    slide out of its way. Releasing drops it into place and calls
    on_reorder(rows)."""

    def __init__(self, on_reorder=None, **kw):
        super().__init__(**kw)
        self.on_reorder = on_reorder
        self.heights = {}        # row -> allocated height (margins included)
        self.wanted = {}         # row -> y it should be at
        self.shown = {}          # row -> y it is drawn at (eased toward wanted)
        self.width = 0
        self.animating = False   # ease rows (while dragging and settling), else snap
        self.tick_id = 0
        self.pressed = None      # row under the press, until it becomes a drag
        self.lifted = None       # the row being dragged
        self.grab = 0.0          # where in the row it was grabbed
        self.pointer = None      # pointer, in the scrolled window's coordinates
        drag = Gtk.GestureDrag(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        drag.connect("drag-begin", self.on_begin)
        drag.connect("drag-update", self.on_update)
        drag.connect("drag-end", self.on_end)
        drag.connect("cancel", self.on_cancel)
        self.add_controller(drag)

    # ----- children -----

    def rows(self):
        out, child = [], self.get_first_child()
        while child is not None:
            out.append(child)
            child = child.get_next_sibling()
        return out

    def append(self, row):
        row.set_parent(self)
        self.queue_resize()

    def remove(self, row):
        if row is self.lifted:
            self.drop_lift()
        if row is self.pressed:              # pressed, not yet lifted: never lift it
            self.pressed = None
        for d in (self.heights, self.wanted, self.shown):
            d.pop(row, None)
        row.unparent()
        self.queue_resize()

    def do_dispose(self):
        for row in self.rows():
            row.unparent()
        Gtk.Widget.do_dispose(self)

    # ----- size -----

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, orientation, for_size):
        lo = hi = 0
        for row in self.rows():
            if not row.get_visible():
                continue
            m, n, _b1, _b2 = row.measure(orientation, for_size)
            if orientation == Gtk.Orientation.VERTICAL:
                lo, hi = lo + m, hi + n
            else:
                lo, hi = max(lo, m), max(hi, n)
        return lo, hi, -1, -1

    def do_size_allocate(self, width, height, _baseline):
        self.width = width
        rows = [r for r in self.rows() if r.get_visible()]
        self.heights = {r: r.measure(Gtk.Orientation.VERTICAL, width)[1] for r in rows}
        order = self.order()
        y, self.wanted = 0, {}
        for r in order:
            self.wanted[r] = y
            y += self.heights[r]
        if self.lifted is not None:
            self.shown[self.lifted] = self.wanted[self.lifted] = self.lifted_y()
        for r in rows:
            if not self.animating or r not in self.shown:
                self.shown[r] = self.wanted[r]
            elif abs(self.shown[r] - self.wanted[r]) > 0.5 and not self.tick_id:
                self.tick_id = self.add_tick_callback(self.on_tick)
            t = Gsk.Transform.new().translate(Graphene.Point().init(0, round(self.shown[r])))
            r.allocate(width, self.heights[r], -1, t)

    def do_snapshot(self, snapshot):
        for row in self.rows():
            if row is not self.lifted:
                self.snapshot_child(row, snapshot)
        if self.lifted is not None:                 # drawn last: above the others
            self.snapshot_child(self.lifted, snapshot)

    # ----- where rows go -----

    def order(self):
        """Rows top to bottom as they should be laid out now: while dragging,
        with the lifted row moved to the slot nearest it."""
        rows = [r for r in self.rows() if r.get_visible()]
        if self.lifted is None or self.lifted not in rows:
            return rows
        rest = [r for r in rows if r is not self.lifted]
        rest.insert(self.slot(rest), self.lifted)
        return rest

    def slot(self, rest):
        """The slot (0..len(rest)) whose center is nearest the lifted row's center."""
        h = self.heights.get(self.lifted, 0)
        center = self.lifted_y() + h / 2
        best, best_d, top = 0, None, 0
        for k in range(len(rest) + 1):
            d = abs(top + h / 2 - center)
            if best_d is None or d < best_d:
                best, best_d = k, d
            if k < len(rest):
                top += self.heights.get(rest[k], 0)
        return best

    def lifted_y(self):
        """The lifted row's top: under the pointer, kept inside the list."""
        y = self.pointer_y() - self.grab
        h = self.heights.get(self.lifted, 0)
        total = sum(self.heights.get(r, 0) for r in self.rows() if r.get_visible())
        return max(0.0, min(total - h, y))

    def pointer_y(self):
        """The pointer's y in this list. Stored in the scroller's coordinates,
        since auto-scroll moves the list under a still pointer."""
        scroller = self.get_ancestor(Gtk.ScrolledWindow)
        if scroller is None or self.pointer is None:
            return 0.0
        ok, p = scroller.compute_point(self, Graphene.Point().init(0, self.pointer))
        return p.y if ok else 0.0

    def row_at(self, y):
        for r in self.rows():
            top = self.shown.get(r, 0)
            if r.get_visible() and top <= y < top + self.heights.get(r, 0):
                return r
        return None

    # ----- dragging -----

    def on_begin(self, gesture, _x, y):
        row = self.row_at(y)
        # A press on a row being edited goes to its text field, not a drag.
        self.pressed = None if row is None or getattr(row, "editing", None) is not None else row
        if self.pressed is None:
            gesture.set_state(Gtk.EventSequenceState.DENIED)

    def on_update(self, gesture, _dx, dy):
        ok, _sx, sy = gesture.get_start_point()
        if not ok:
            return
        if self.lifted is None:
            if self.pressed is None or abs(dy) < LIFT_AFTER_PX:
                return
            if self.pressed.get_parent() is not self:   # removed (rebuilt) since the press
                self.pressed = None
                return
            # A drag, not a click: take the press away from the row's button.
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            self.lifted, self.pressed = self.pressed, None
            self.grab = sy - self.shown.get(self.lifted, 0)
            self.lifted.add_css_class("lifted")
            self.animating = True
            self.start_tick()
        self.set_pointer(sy + dy)
        self.queue_allocate()

    def set_pointer(self, y):
        scroller = self.get_ancestor(Gtk.ScrolledWindow)
        if scroller is not None:
            ok, p = self.compute_point(scroller, Graphene.Point().init(0, y))
            self.pointer = p.y if ok else None

    def on_end(self, *_a):
        self.pressed = None
        if self.lifted is None:
            return
        order = self.order()
        self.drop_lift()
        # Settle: the dropped row glides from where it was let go into its slot.
        before = self.rows()
        for prev, r in zip([None] + order, order):
            if r.get_prev_sibling() is not prev:
                r.insert_after(self, prev)
        self.queue_allocate()
        if self.rows() != before and self.on_reorder is not None:
            self.on_reorder(self.rows())

    def on_cancel(self, *_a):
        """An interrupted drag: the row glides back to where it was, nothing saved.
        (drag-end may follow; with nothing lifted it does nothing.)"""
        self.pressed = None
        if self.lifted is not None:
            self.drop_lift()
            self.start_tick()
            self.queue_allocate()

    def drop_lift(self):
        if self.lifted is not None:
            self.lifted.remove_css_class("lifted")
        self.lifted = None
        self.pointer = None

    # ----- motion -----

    def start_tick(self):
        if not self.tick_id:
            self.tick_id = self.add_tick_callback(self.on_tick)

    def on_tick(self, _widget, _clock):
        if self.lifted is not None:
            self.autoscroll()
        settled = True
        for r, want in self.wanted.items():
            if r is self.lifted:
                continue
            y = self.shown.get(r, want)
            if abs(want - y) < 0.5:
                self.shown[r] = want
            else:
                self.shown[r] = y + (want - y) * EASE
                settled = False
        self.queue_allocate()
        if settled and self.lifted is None:
            self.animating = False
            self.tick_id = 0
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def autoscroll(self):
        scroller = self.get_ancestor(Gtk.ScrolledWindow)
        if scroller is None or self.pointer is None:
            return
        h, y = scroller.get_height(), self.pointer
        if y < EDGE_PX:
            speed = -(EDGE_PX - y) / EDGE_PX
        elif y > h - EDGE_PX:
            speed = (y - (h - EDGE_PX)) / EDGE_PX
        else:
            return
        adj = scroller.get_vadjustment()
        adj.set_value(adj.get_value() + speed * SCROLL_PX)
