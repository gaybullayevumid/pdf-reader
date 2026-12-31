"""The page view: layout modes, zoom, rotation, text selection, highlights, search matches and links.

The view scrolls itself inside a Gtk.ScrolledWindow and pages are rendered when they come into view, so documents of any
length work. Pages are textures, so the graphics card does the scrolling.
"""

import math
import sys
from collections import OrderedDict

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Poppler", "0.18")
from gi.repository import Gdk, GLib, GObject, Graphene, Gsk, Gtk, Poppler  # noqa: E402

from . import core  # noqa: E402

PX_PER_PT = 96.0 / 72.0
GAP = 12
PADDING = 16
MIN_ZOOM, MAX_ZOOM = 0.1, 5.0
MAX_PAGE_PIXELS = 24_000_000
CACHE_BYTES = 320 * 1024 * 1024
TEXT_CACHE = 64
WHEEL_STEP = 70

SELECTION = (0.20, 0.52, 0.90, 0.35)
MARKER = (1.0, 0.86, 0.25)
MARKER_NIGHT = (0.45, 0.36, 0.0)
MATCH = (1.0, 0.65, 0.15, 0.40)
CURRENT_MATCH = (1.0, 0.45, 0.0, 0.65)


def goto_target(doc, action):
    """(page index, top in points from the bottom or None) of a "go to" action, or None."""
    goto = action.goto_dest  # must stay referenced: it owns the destination
    dest = goto.dest
    if dest is not None and dest.type == Poppler.DestType.NAMED:
        dest = doc.find_dest(dest.named_dest) if dest.named_dest else None
    if dest is None or not 1 <= dest.page_num <= doc.get_n_pages():
        return None
    # the change_top flag is a C bit field that PyGObject misreads; an unset top is 0
    has_top = dest.top > 0 and dest.type in (Poppler.DestType.XYZ, Poppler.DestType.FITH,
                                             Poppler.DestType.FITBH, Poppler.DestType.FITR)
    return dest.page_num - 1, dest.top if has_top else None


def render_page(page, width, height, rotation=0, night=False):
    """Renders a page into a surface of exactly width x height pixels."""
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, max(int(width), 1), max(int(height), 1))
    cr = cairo.Context(surface)
    cr.set_source_rgb(1, 1, 1)
    cr.paint()
    w, h = page.get_size()
    shown_w, shown_h = (h, w) if rotation % 180 else (w, h)
    cr.save()
    cr.scale(surface.get_width() / max(shown_w, 1), surface.get_height() / max(shown_h, 1))
    cr.translate(shown_w / 2, shown_h / 2)
    cr.rotate(math.radians(rotation))
    cr.translate(-w / 2, -h / 2)
    page.render(cr)
    cr.restore()
    if night:
        cr.set_operator(cairo.OPERATOR_DIFFERENCE)
        cr.set_source_rgb(1, 1, 1)
        cr.paint()
    surface.flush()
    return surface


def page_texture(page, width, height, rotation=0, night=False):
    surface = render_page(page, width, height, rotation, night)
    native = Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED if sys.byteorder == "little" else \
        Gdk.MemoryFormat.A8R8G8B8_PREMULTIPLIED  # how cairo stores ARGB32
    return Gdk.MemoryTexture.new(surface.get_width(), surface.get_height(), native,
                                 GLib.Bytes.new(bytes(surface.get_data())), surface.get_stride())


def rgba(r, g, b, a=1.0):
    color = Gdk.RGBA()
    color.red, color.green, color.blue, color.alpha = r, g, b, a
    return color


def box(x, y, w, h):
    return Graphene.Rect().init(x, y, w, h)


class PdfView(Gtk.Widget, Gtk.Scrollable):
    __gsignals__ = {
        "changed": (GObject.SignalFlags.RUN_FIRST, None, ()),  # page, zoom, mode or rotation
        "link-activated": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "context-menu": (GObject.SignalFlags.RUN_FIRST, None, (float, float, int, int)),  # x, y, page, caret
    }
    # the Gtk.Scrollable interface; the scrolled window sets the adjustments
    hadjustment = GObject.Property(type=Gtk.Adjustment)
    vadjustment = GObject.Property(type=Gtk.Adjustment)
    hscroll_policy = GObject.Property(type=Gtk.ScrollablePolicy, default=Gtk.ScrollablePolicy.MINIMUM)
    vscroll_policy = GObject.Property(type=Gtk.ScrollablePolicy, default=Gtk.ScrollablePolicy.MINIMUM)

    def __init__(self, doc, highlights_of):
        super().__init__(hexpand=True, vexpand=True, focusable=True, overflow=Gtk.Overflow.HIDDEN)
        self.doc = doc
        self.highlights_of = highlights_of  # page -> [{"start", "end"}]
        self.base_sizes = []
        for i in range(doc.get_n_pages()):
            page = doc.get_page(i)
            w, h = page.get_size() if page is not None else (595, 842)
            self.base_sizes.append((max(w, 1.0), max(h, 1.0)))
        self.sizes = list(self.base_sizes)
        self.scale = PX_PER_PT  # px per point
        self.fit = "width"      # "width", "page" or None: applied again when the size changes
        self.mode = core.CONTINUOUS
        self.rotation = 0
        self.night = self.dark = False
        self.current = 0
        self.matches = {}       # page -> [(start, end)]
        self.current_match = None  # (page, start, end)

        self._cache = OrderedDict()
        self._cache_bytes = 0
        self._broken = set()
        self._texts = OrderedDict()
        self._links = {}
        self._render_id = self._notify_id = self._autoscroll_id = 0
        self._allocating = self._configuring = False
        self._anchor = self._focus = None  # (page, caret)
        self._selecting = False
        self._press_link = None
        self._pan = (0, 0)
        self._pointer = self._press_at = (0, 0)
        self._turn = 0.0
        self._turn_time = 0
        self._pinch = 1.0

        self.scroller = Gtk.ScrolledWindow(child=self)
        self.vadj, self.hadj = self.vadjustment, self.hadjustment
        self.vadj.connect("value-changed", self._on_scrolled)
        self.hadj.connect("value-changed", lambda *_: self.queue_draw())
        self._add_controllers()
        self._relayout()

    def _add_controllers(self):
        scroll = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES,
                                           propagation_phase=Gtk.PropagationPhase.CAPTURE)
        scroll.connect("scroll", self._on_scroll)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._on_motion)
        select = Gtk.GestureDrag(button=Gdk.BUTTON_PRIMARY)
        select.connect("drag-begin", self._on_select_begin)
        select.connect("drag-update", self._on_select_update)
        select.connect("drag-end", self._on_select_end)
        click = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY)
        click.connect("pressed", self._on_click)
        click.connect("released", self._on_tap)
        pan = Gtk.GestureDrag(button=Gdk.BUTTON_MIDDLE)
        pan.connect("drag-begin", self._on_pan_begin)
        pan.connect("drag-update", self._on_pan_update)
        menu = Gtk.GestureClick(button=Gdk.BUTTON_SECONDARY)
        menu.connect("pressed", self._on_menu)
        pinch = Gtk.GestureZoom()
        pinch.connect("begin", lambda *_: setattr(self, "_pinch", self.zoom))
        pinch.connect("scale-changed", self._on_pinch)
        for controller in (scroll, motion, select, click, pan, menu, pinch):
            self.add_controller(controller)
        select.group(click)

    def close(self):
        """Stops all pending work; called when the document's tab closes."""
        for name in ("_render_id", "_notify_id", "_autoscroll_id"):
            if getattr(self, name):
                GLib.source_remove(getattr(self, name))
                setattr(self, name, 0)
        self._cache.clear()

    def _changed(self):
        if not self._allocating:
            self.emit("changed")
        elif not self._notify_id:  # other widgets must not change while GTK is allocating
            self._notify_id = GLib.idle_add(self._changed_later)

    def _changed_later(self):
        self._notify_id = 0
        self.emit("changed")
        return False

    def restore(self, page=0, zoom=None, fit="width", mode=core.CONTINUOUS, rotation=0):
        """Shows the document the way it was left."""
        self.mode = mode if mode in core.MODES else core.CONTINUOUS
        self._set_rotation(rotation if rotation in (0, 90, 180, 270) else 0)
        self.fit = fit if fit in ("width", "page") else None
        if self.fit is None:
            self.scale = min(max(zoom or 1.0, MIN_ZOOM), MAX_ZOOM) * PX_PER_PT
        self.current = min(max(page, 0), self.page_count - 1)
        self._relayout()
        self.goto_page(page)

    @property
    def page_count(self):
        return len(self.sizes)

    @property
    def zoom(self):
        return self.scale / PX_PER_PT

    # ---- layout ---------------------------------------------------------------------------------

    def _view(self):
        return max(self.get_width(), 1), max(self.get_height(), 1)

    def _relayout(self):
        vw, vh = self._view()
        if self.fit:
            w = core.max_row_width(self.sizes, self.mode, GAP)
            scale = (vw - 2 * PADDING) / w
            if self.fit == "page":
                w, h = core.row_size(self.sizes, self.mode, self.current, GAP)
                scale = min((vw - 2 * PADDING) / w, (vh - 2 * PADDING) / h)
            self.scale = min(max(scale, MIN_ZOOM * PX_PER_PT), MAX_ZOOM * PX_PER_PT)
        self.layout = core.PageLayout(self.sizes, self.scale, self.mode, vw, vh, PADDING, GAP)
        for adj, upper, size in ((self.vadj, self.layout.total, vh), (self.hadj, self.layout.width, vw)):
            self._configuring = True
            adj.configure(min(adj.get_value(), max(upper - size, 0)), 0, max(upper, size), 40, size * 0.9, size)
            self._configuring = False
        self.queue_draw()

    def _change(self, apply, at=None):
        """Runs a layout change and keeps the point at `at` (default: the top of the view) in place."""
        x, y = at or (self._view()[0] / 2, 0)
        page = self._hit(x, y)[0] if at else self.current
        px, py = self._page_xy(page)
        rx, ry = (x - px) / self.scale, (y - py) / self.scale
        before = self.current
        apply()
        self._relayout()
        left, top = self.layout.lefts[page], self.layout.tops[page]
        self._set(self.hadj, left + rx * self.scale - x)
        self._set(self.vadj, top + ry * self.scale - y)
        if at is None:
            self._set_current(before)
        self.queue_draw()
        self._changed()

    def _page_xy(self, page):
        """Top left corner of a page relative to the view."""
        return self.layout.lefts[page] - self.hadj.get_value(), self.layout.tops[page] - self.vadj.get_value()

    @staticmethod
    def _set(adj, value):
        adj.set_value(min(max(value, 0), max(adj.get_upper() - adj.get_page_size(), 0)))

    def set_zoom(self, zoom, at=None):
        def apply():
            self.fit = None
            self.scale = min(max(zoom, MIN_ZOOM), MAX_ZOOM) * PX_PER_PT
        self._change(apply, at)

    def zoom_by(self, factor, at=None):
        self.set_zoom(self.zoom * factor, at)

    def set_fit(self, fit):
        page = self.current
        self._change(lambda: setattr(self, "fit", fit))
        if fit == "page":
            self.goto_page(page)

    def set_mode(self, mode):
        if mode == self.mode:
            return
        page = self.current
        self._change(lambda: setattr(self, "mode", mode))
        self.goto_page(page)

    def _set_rotation(self, rotation):
        self.rotation = rotation
        self.sizes = [(h, w) if rotation % 180 else (w, h) for w, h in self.base_sizes]

    def rotate(self):
        page = self.current
        self._change(lambda: self._set_rotation((self.rotation + 90) % 360))
        self.goto_page(page)

    def set_colors(self, night, dark):
        self.night, self.dark = night, dark
        self.queue_draw()

    def do_measure(self, _orientation, _for_size):
        return 100, 400, -1, -1

    def do_size_allocate(self, _width, _height, _baseline):
        self._allocating = True
        try:
            self._change(lambda: None)
        finally:
            self._allocating = False

    # ---- navigation -----------------------------------------------------------------------------

    def goto_page(self, index, top=None):
        """Shows a page; `top` is a destination's top in points from the bottom of the page."""
        index = min(max(index, 0), self.page_count - 1)
        y = self.layout.tops[index] - PADDING
        if top is not None and self.mode != core.SINGLE:
            h = self.base_sizes[index][1]
            _, dy = self._to_display(index, 0, min(max(h - top, 0), h))
            y = self.layout.tops[index] + dy * self.scale - GAP
        self._set(self.vadj, y)
        self._set_current(index)  # also when the end of the document stops the scrolling early
        self.queue_draw()

    def step_page(self, direction):
        if direction > 0:
            self.goto_page(core.row_start(self.current, self.mode) + core.per_row(self.mode))
        else:
            self.goto_page(core.row_start(self.current, self.mode) - core.per_row(self.mode))

    def scroll_by(self, dy=0.0, dx=0.0):
        if dy and not (self.mode == core.SINGLE and self._limit_to_page(dy)):
            self._set(self.vadj, self.vadj.get_value() + dy)
        if dx:
            self._set(self.hadj, self.hadj.get_value() + dx)

    def scroll_screen(self, direction):
        self.scroll_by(direction * self.vadj.get_page_size() * 0.9)

    def _slot(self):
        """First and last scroll offset at which the current page is alone on screen."""
        top = self.layout.tops[self.current] - PADDING
        height = self.sizes[self.current][1] * self.scale + 2 * PADDING
        return top, top + max(height - self.vadj.get_page_size(), 0)

    def _limit_to_page(self, dy):
        """In single page mode scrolling stops at the page's edge, and only then turns the page."""
        first, last = self._slot()
        value = self.vadj.get_value()
        if dy > 0 and value < last - 1:
            self._set(self.vadj, min(value + dy, last))
        elif dy < 0 and value > first + 1:
            self._set(self.vadj, max(value + dy, first))
        elif dy > 0:
            if self.current < self.page_count - 1:
                self.goto_page(self.current + 1)
        elif self.current > 0:
            self.goto_page(self.current - 1)
            self._set(self.vadj, self._slot()[1])
        return True

    def _set_current(self, page):
        if page != self.current:
            self.current = page
            self._changed()

    def _on_scrolled(self, *_):
        if self._configuring:
            return
        top, size = self.vadj.get_value(), self.vadj.get_page_size()
        if top > 0 and top >= self.vadj.get_upper() - size - 1:
            page = core.row_start(self.page_count - 1, self.mode)
        else:
            page = self.layout.page_at(top + size / 3)
        if core.row_start(self.current, self.mode) != page:
            self._set_current(page)
        self.queue_draw()

    # ---- coordinates ----------------------------------------------------------------------------

    def _to_page(self, page, x, y):
        """Displayed points to the page's own points (y down), undoing the rotation."""
        w, h = self.base_sizes[page]
        return {90: (y, h - x), 180: (w - x, h - y), 270: (w - y, x)}.get(self.rotation, (x, y))

    def _to_display(self, page, x, y):
        w, h = self.base_sizes[page]
        return {90: (h - y, x), 180: (w - x, h - y), 270: (y, w - x)}.get(self.rotation, (x, y))

    def _hit(self, x, y):
        """The page nearest to a view point, and the point on it in the page's own points."""
        dx, dy = x + self.hadj.get_value(), y + self.vadj.get_value()
        page = self.layout.page_at(dy)
        step = core.per_row(self.mode)
        height = core.row_size(self.sizes, self.mode, page, GAP)[1] * self.scale
        if page + step < self.page_count and dy > (self.layout.tops[page] + height + self.layout.tops[page + step]) / 2:
            page += step
        if step == 2 and page + 1 < self.page_count and dx >= self.layout.lefts[page + 1] - GAP * self.scale / 2:
            page += 1
        px, py = self._page_xy(page)
        return (page, *self._to_page(page, (x - px) / self.scale, (y - py) / self.scale))

    # ---- text and links -------------------------------------------------------------------------

    def text(self, page):
        hit = self._texts.get(page)
        if hit is None:
            try:
                p = self.doc.get_page(page)
                ok, rects = p.get_text_layout()
                boxes = [(r.x1, min(r.y1, r.y2), r.x2, max(r.y1, r.y2)) for r in rects] if ok else []
                hit = core.PageText(p.get_text() or "", boxes)
            except Exception as e:  # a page without readable text is still shown
                print(f"pdf-reader: no text on page {page + 1}: {e}", file=sys.stderr)
                hit = core.PageText("", [])
            self._texts[page] = hit
            if len(self._texts) > TEXT_CACHE:
                self._texts.popitem(last=False)
        else:
            self._texts.move_to_end(page)
        return hit

    def find_on(self, page, query):
        """Matches on a page. Reads only the text: the boxes of the characters take most of the time."""
        if page in self._texts:
            return self._texts[page].find_all(query)
        try:
            return core.find_in(self.doc.get_page(page).get_text() or "", query)
        except Exception:  # a page without readable text
            return []

    def _link_at(self, page, x, y):
        """("uri", address) or ("page", index, top) under a point of a page."""
        if page not in self._links:
            links = []
            for m in self.doc.get_page(page).get_link_mapping():
                a, action = m.area, m.action
                target = None
                if action.type == Poppler.ActionType.URI:
                    target = ("uri", action.uri.uri)
                elif action.type == Poppler.ActionType.GOTO_DEST:
                    dest = goto_target(self.doc, action)
                    target = ("page", *dest) if dest else None
                if target:
                    h = self.base_sizes[page][1]
                    links.append((min(a.x1, a.x2), h - max(a.y1, a.y2), max(a.x1, a.x2), h - min(a.y1, a.y2), target))
            self._links[page] = links
        return next((link[4] for link in self._links[page]
                     if link[0] <= x <= link[2] and link[1] <= y <= link[3]), None)

    # ---- selection ------------------------------------------------------------------------------

    def selection(self):
        """[(page, start, end)] without the spaces at the ends, or an empty list."""
        if self._anchor is None or self._anchor == self._focus:
            return []
        (p1, c1), (p2, c2) = sorted((self._anchor, self._focus))
        out = []
        for page in range(p1, p2 + 1):
            text = self.text(page)
            start, end = text.trim(c1 if page == p1 else 0, c2 if page == p2 else len(text))
            if start < end:
                out.append((page, start, end))
        return out

    @property
    def has_selection(self):
        return self._anchor is not None and self._anchor != self._focus

    def selected_text(self):
        return "\n".join(self.text(p).text[a:b] for p, a, b in self.selection())

    def select_all(self):
        self._anchor = (0, 0)
        self._focus = (self.page_count - 1, sys.maxsize)
        self.queue_draw()

    def clear_selection(self):
        self._anchor = self._focus = None
        self.queue_draw()

    def _selected_on(self, page):
        if not self.has_selection:
            return None
        (p1, c1), (p2, c2) = sorted((self._anchor, self._focus))
        if not p1 <= page <= p2:
            return None
        return c1 if page == p1 else 0, c2 if page == p2 else sys.maxsize

    def show_match(self, match):
        """Marks the current match and scrolls to it unless it is comfortably in view."""
        self.current_match = match
        page, start, end = match
        rects = self.text(page).rects(start, end)
        if rects:
            x, y, w, h = self._display_rect(page, rects[0])
            vw, vh = self._view()
            if not (60 <= y and y + h <= vh - 60):
                if self.mode == core.SINGLE:
                    self.goto_page(page)
                    y = self._display_rect(page, rects[0])[1]
                    first, last = self._slot()
                    self._set(self.vadj, min(max(self.vadj.get_value() + y - vh / 3, first), last))
                else:
                    self._set(self.vadj, self.vadj.get_value() + y - vh / 3)
            if x < 0 or x + w > vw:
                self._set(self.hadj, self.hadj.get_value() + x - vw / 3)
        self.queue_draw()

    # ---- input ----------------------------------------------------------------------------------

    def _on_scroll(self, controller, _dx, dy):
        """Ctrl zooms and single page mode turns pages; everything else is left to the scrolled window."""
        pixels = controller.get_unit() == Gdk.ScrollUnit.SURFACE  # a touchpad; otherwise wheel notches
        if controller.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK:
            if dy:
                self.zoom_by(1.1 ** (-dy / 30 if pixels else -dy), self._pointer)
            return True
        if self.mode != core.SINGLE or not dy or controller.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK:
            return False
        first, last = self._slot()
        value = self.vadj.get_value()
        if (dy > 0 and value >= last - 1) or (dy < 0 and value <= first + 1):
            # one notch turns one page; a touchpad swipe must not run through many
            step = dy / 60 if pixels else dy
            self._turn = self._turn + step if self._turn * step > 0 else step
            now = GLib.get_monotonic_time()
            if abs(self._turn) < 1 or now - self._turn_time < 250_000:
                return True
            self._turn, self._turn_time = 0.0, now
        self.scroll_by(dy if pixels else dy * WHEEL_STEP)
        return True

    def _on_pinch(self, gesture, scale):
        ok, x, y = gesture.get_bounding_box_center()
        self.set_zoom(self._pinch * scale, (x, y) if ok else None)

    @staticmethod
    def _is_touch(gesture):
        device = gesture.get_device()
        return device is not None and device.get_source() == Gdk.InputSource.TOUCHSCREEN

    def _on_menu(self, gesture, _n, x, y):
        self.grab_focus()
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)
        page, px, py = self._hit(x, y)
        self.emit("context-menu", x, y, page, self.text(page).caret_at(px, py))

    def _on_pan_begin(self, _g, _x, _y):
        self._pan = (self.hadj.get_value(), self.vadj.get_value())

    def _on_pan_update(self, _g, dx, dy):
        self._set(self.hadj, self._pan[0] - dx)
        self._set(self.vadj, self._pan[1] - dy)

    def _on_click(self, _g, n, x, y):
        """A double click selects a word."""
        self.grab_focus()
        if n != 2:
            return
        page, px, py = self._hit(x, y)
        start, end = self.text(page).word_at(px, py)
        if start < end:
            self._selecting = False
            self._anchor, self._focus = (page, start), (page, end)
            self.queue_draw()

    def _on_tap(self, gesture, n, x, y):
        """Touch scrolls instead of selecting, so a finger follows links with a tap."""
        if n == 1 and self._is_touch(gesture):
            self._follow(self._link_at(*self._hit(x, y)))

    def _on_select_begin(self, gesture, x, y):
        if self._is_touch(gesture):
            gesture.set_state(Gtk.EventSequenceState.DENIED)
            return
        self.press(x, y, bool(gesture.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK))

    def _on_select_update(self, _g, dx, dy):
        self.drag(self._press_at[0] + dx, self._press_at[1] + dy)

    def _on_select_end(self, _g, dx, dy):
        self.release(self._press_at[0] + dx, self._press_at[1] + dy)

    def press(self, x, y, extend=False):
        page, px, py = self._hit(x, y)
        caret = (page, self.text(page).caret_at(px, py))
        extend = extend and self._anchor is not None
        self._press_link = None if extend else self._link_at(page, px, py)
        self._press_at = self._pointer = (x, y)
        self._selecting = True
        if not extend:
            self._anchor = caret
        self._focus = caret
        self.queue_draw()

    def drag(self, x, y):
        self._pointer = (x, y)
        if self._selecting and math.dist(self._pointer, self._press_at) > 2:
            self._extend()
            if not 0 <= y <= self._view()[1] and not self._autoscroll_id:
                self._autoscroll_id = GLib.timeout_add(30, self._autoscroll)

    def release(self, x, y):
        if not self._selecting:
            return
        self._selecting = False
        link, self._press_link = self._press_link, None
        if link and math.dist((x, y), self._press_at) <= 4:
            self._follow(link)

    def _follow(self, link):
        if not link:
            return
        self.clear_selection()
        if link[0] == "uri":
            self.emit("link-activated", link[1])
        else:
            self.goto_page(link[1], link[2])

    def _on_motion(self, _c, x, y):
        if self._selecting:
            return
        self._pointer = (x, y)
        page, px, py = self._hit(x, y)
        link = self._link_at(page, px, py)
        self.set_cursor_from_name("pointer" if link else "text" if self.text(page).over_text(px, py) else "default")
        self.set_tooltip_text(link[1] if link and link[0] == "uri" else None)

    def _extend(self):
        page, x, y = self._hit(*self._pointer)
        self._focus = (page, self.text(page).caret_at(x, y))
        self.queue_draw()

    def _autoscroll(self):
        y, vh = self._pointer[1], self._view()[1]
        past = y if y < 0 else y - vh
        if not self._selecting or 0 <= y <= vh:
            self._autoscroll_id = 0
            return False
        self._set(self.vadj, self.vadj.get_value() + min(max(past * 0.25, -200), 200) + math.copysign(4, past))
        self._extend()
        return True

    # ---- drawing --------------------------------------------------------------------------------

    def _dpr(self):
        """Pixels per logical pixel, fractional scaling included."""
        native = self.get_native()
        surface = native.get_surface() if native else None
        return surface.get_scale() if surface else self.get_scale_factor()

    def _key(self, page):
        return page, round(self.scale, 4), self._dpr(), self.rotation, self.night

    def _pixels(self, page):
        """Size in pixels at which a page is rendered; huge zooms are capped."""
        dpr = self._dpr()
        w, h = (v * self.scale * dpr for v in self.sizes[page])
        shrink = min(1.0, math.sqrt(MAX_PAGE_PIXELS / max(w * h, 1)))
        return max(math.ceil(w * shrink), 1), max(math.ceil(h * shrink), 1)

    def _visible(self):
        top = self.vadj.get_value()
        bottom = top + self._view()[1]
        i = self.layout.page_at(top)
        while i < self.page_count and self.layout.tops[i] < bottom:
            yield i
            i += 1

    def _render_next(self):
        """Renders one missing visible page per call, then a page ahead, so the window stays responsive."""
        visible = list(self._visible())
        wanted = visible + ([visible[-1] + 1] if visible and visible[-1] + 1 < self.page_count else [])
        for page in wanted:
            key = self._key(page)
            if key in self._cache or key in self._broken:
                continue
            try:
                texture = page_texture(self.doc.get_page(page), *self._pixels(page), self.rotation, self.night)
            except Exception as e:  # a broken page must not break the others
                print(f"pdf-reader: cannot draw page {page + 1}: {e}", file=sys.stderr)
                self._broken.add(key)
                return True
            self._cache[key] = texture
            self._cache_bytes += texture.get_width() * texture.get_height() * 4
            while self._cache_bytes > CACHE_BYTES and len(self._cache) > max(len(wanted), 3):
                _, old = self._cache.popitem(last=False)
                self._cache_bytes -= old.get_width() * old.get_height() * 4
            self.queue_draw()
            return True
        self._render_id = 0
        return False

    def _texture(self, page):
        """The page's picture; until it is ready, the same page at another zoom."""
        key = self._key(page)
        hit = self._cache.get(key)
        if hit is not None:
            self._cache.move_to_end(key)
            return hit
        if not self._render_id:
            self._render_id = GLib.idle_add(self._render_next)
        return next((t for k, t in reversed(self._cache.items()) if k[0] == page and k[3:] == key[3:]), None)

    def _display_rect(self, page, rect):
        """A box in the page's points as (x, y, w, h) in the view."""
        px, py = self._page_xy(page)
        x1, y1 = self._to_display(page, rect[0], rect[1])
        x2, y2 = self._to_display(page, rect[2], rect[3])
        return (px + min(x1, x2) * self.scale, py + min(y1, y2) * self.scale,
                abs(x2 - x1) * self.scale, abs(y2 - y1) * self.scale)

    def do_snapshot(self, snapshot):
        dark = self.dark or self.night
        vw, vh = self._view()
        snapshot.append_color(rgba(0.12, 0.12, 0.13) if dark else rgba(0.90, 0.90, 0.91), box(0, 0, vw, vh))
        dpr = self._dpr()
        for page in self._visible():
            x, y = (round(v * dpr) / dpr for v in self._page_xy(page))  # on whole pixels, so text stays sharp
            w, h = (v * self.scale for v in self.sizes[page])
            outline = Gsk.RoundedRect()
            outline.init_from_rect(box(x, y, w, h), 0)
            snapshot.append_outset_shadow(outline, rgba(0, 0, 0, 0.5 if dark else 0.22), 0, 1, 1, 5)
            texture = self._texture(page)
            marks = self.highlights_of(page) if texture else []
            if marks:
                snapshot.push_blend(Gsk.BlendMode.SCREEN if self.night else Gsk.BlendMode.MULTIPLY)
            if texture:
                snapshot.append_texture(texture, box(x, y, w, h))
            else:
                snapshot.append_color(rgba(0, 0, 0) if self.night else rgba(1, 1, 1), box(x, y, w, h))
                continue
            if marks:
                snapshot.pop()
                for m in marks:
                    self._fill(snapshot, page, m["start"], m["end"], MARKER_NIGHT if self.night else MARKER)
                snapshot.pop()
            for start, end in self.matches.get(page, ()):
                self._fill(snapshot, page, start, end,
                           CURRENT_MATCH if (page, start, end) == self.current_match else MATCH)
            selected = self._selected_on(page)
            if selected:
                self._fill(snapshot, page, *selected, SELECTION)
        if not self._render_id:  # also prepares the page after the visible ones
            self._render_id = GLib.idle_add(self._render_next)

    def _fill(self, snapshot, page, start, end, color):
        for rect in self.text(page).rects(start, end):
            snapshot.append_color(rgba(*color), box(*self._display_rect(page, rect)))
