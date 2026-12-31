"""The side pane of a document: page thumbnails, table of contents and notes."""

import math

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Poppler", "0.18")
from gi.repository import Gdk, GLib, GObject, Gtk, Pango, Poppler  # noqa: E402

from .i18n import tr  # noqa: E402
from .viewer import goto_target, render_page  # noqa: E402
from .widgets import ELLIPSIZE_END, Translated, image, label  # noqa: E402

THUMB_W, THUMB_H, LABEL_H, SPACE = 130, 170, 22, 12
SLOT = THUMB_H + LABEL_H + SPACE
MAX_THUMBS = 200


class Thumbnails(Gtk.Box):
    """A virtual list of page pictures; only the visible ones are rendered."""

    __gsignals__ = {"page-activated": (GObject.SignalFlags.RUN_FIRST, None, (int,))}

    def __init__(self, doc):
        super().__init__()
        self.doc, self.count = doc, doc.get_n_pages()
        self.current, self.rotation, self.night = 0, 0, False
        self._cache = {}
        self._render_id = 0
        self.adj = Gtk.Adjustment()
        self.adj.connect("value-changed", lambda *_: self.area.queue_draw())
        self.area = Gtk.DrawingArea(hexpand=True, vexpand=True)
        self.area.add_events(Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.SMOOTH_SCROLL_MASK |
                             Gdk.EventMask.BUTTON_PRESS_MASK)
        self.area.connect("draw", self._on_draw)
        self.area.connect("size-allocate", self._on_size)
        self.area.connect("scroll-event", self._on_scroll)
        self.area.connect("button-press-event", self._on_press)
        self.pack_start(self.area, True, True, 0)
        self.pack_start(Gtk.Scrollbar(orientation=Gtk.Orientation.VERTICAL, adjustment=self.adj), False, False, 0)
        self.connect("destroy", self._on_destroy)

    def _on_destroy(self, *_):
        if self._render_id:
            GLib.source_remove(self._render_id)
            self._render_id = 0

    def _scroll_to(self, value):
        self.adj.set_value(min(max(value, 0), max(self.adj.get_upper() - self.adj.get_page_size(), 0)))

    def _on_size(self, _w, alloc):
        h = alloc.height
        self.adj.configure(self.adj.get_value(), 0, max(self.count * SLOT + SPACE, h), SLOT, h * 0.9, h)
        self.reveal()

    def reveal(self):
        top, size = self.current * SLOT, self.adj.get_page_size()
        if top < self.adj.get_value():
            self._scroll_to(top)
        elif top + SLOT + SPACE > self.adj.get_value() + size:
            self._scroll_to(top + SLOT + SPACE - size)
        self.area.queue_draw()

    def update(self, current, rotation, night):
        if (rotation, night) != (self.rotation, self.night):
            self._cache.clear()
        moved = current != self.current
        self.current, self.rotation, self.night = current, rotation, night
        self.reveal() if moved else self.area.queue_draw()

    def _on_scroll(self, _w, ev):
        ok, _dx, dy = ev.get_scroll_deltas()
        if not ok:
            dy = {Gdk.ScrollDirection.UP: -1, Gdk.ScrollDirection.DOWN: 1}.get(ev.direction, 0)
        self._scroll_to(self.adj.get_value() + dy * 80)
        return True

    def _on_press(self, _w, ev):
        page = int((ev.y + self.adj.get_value()) // SLOT)
        if ev.button == Gdk.BUTTON_PRIMARY and 0 <= page < self.count:
            self.emit("page-activated", page)
        return True

    def _visible(self):
        top = self.adj.get_value()
        return range(int(top // SLOT), min(int((top + self.adj.get_page_size()) // SLOT) + 1, self.count))

    def _render_next(self):
        dpr = self.area.get_scale_factor()
        for page in self._visible():
            if page in self._cache:
                continue
            try:
                p = self.doc.get_page(page)
                w, h = p.get_size()
                if self.rotation % 180:
                    w, h = h, w
                k = min(THUMB_W / w, THUMB_H / h) * dpr
                self._cache[page] = render_page(p, math.ceil(w * k), math.ceil(h * k), self.rotation, self.night)
            except Exception:  # shown as an empty page
                self._cache[page] = None
            keep = set(self._visible())
            while len(self._cache) > MAX_THUMBS:
                del self._cache[next(k for k in self._cache if k not in keep)]
            self.area.queue_draw()
            return True
        self._render_id = 0
        return False

    def _on_draw(self, widget, cr):
        width, dpr = widget.get_allocated_width(), widget.get_scale_factor()
        style = widget.get_style_context()
        color = style.get_color(Gtk.StateFlags.NORMAL)
        missing = False
        for page in self._visible():
            y = page * SLOT + SPACE - self.adj.get_value()
            surface = self._cache.get(page)
            missing = missing or page not in self._cache
            w, h = (surface.get_width() / dpr, surface.get_height() / dpr) if surface else (THUMB_H * 0.7, THUMB_H)
            x, top = (width - w) / 2, y + (THUMB_H - h)
            if page == self.current:
                cr.set_source_rgb(0.21, 0.52, 0.89)
                cr.rectangle(x - 3, top - 3, w + 6, h + 6)
                cr.fill()
            cr.rectangle(x, top, w, h)
            if surface:
                cr.save()
                cr.translate(x, top)
                cr.scale(1 / dpr, 1 / dpr)
                cr.set_source_surface(surface, 0, 0)
                cr.paint()
                cr.restore()
                cr.new_path()
            else:
                cr.set_source_rgb(*((0, 0, 0) if self.night else (1, 1, 1)))
                cr.fill()
            text = widget.create_pango_layout(str(page + 1))
            text.set_width(width * Pango.SCALE)
            text.set_alignment(Pango.Alignment.CENTER)
            Gdk.cairo_set_source_rgba(cr, color)
            Gtk.render_layout(style, cr, 0, y + THUMB_H + 4, text)
        if missing and not self._render_id:
            self._render_id = GLib.idle_add(self._render_next)
        return False


class SidePane(Gtk.Box, Translated):
    """`owner` is the document view: it provides doc, path, view, annotations and changes to notes."""

    TABS = ("pages", "contents", "notes")

    def __init__(self, owner):
        Gtk.Box.__init__(self, orientation=Gtk.Orientation.VERTICAL)
        Translated.__init__(self)
        self.owner = owner
        self.set_size_request(230, -1)
        self.stack = Gtk.Stack()
        switcher = Gtk.StackSwitcher(stack=self.stack, homogeneous=True, margin=8)
        self.pack_start(switcher, False, False, 0)
        self.pack_start(self.stack, True, True, 0)

        self.thumbs = Thumbnails(owner.doc)
        self.thumbs.connect("page-activated", lambda _w, page: owner.view.goto_page(page))
        self.notes = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.notes.connect("row-activated", lambda _l, row: row.go())
        for name, child in zip(self.TABS, (self.thumbs, self._contents(), self._scrolled(self.notes))):
            self.stack.add_named(child, name)
            self.t(lambda text, c=child: self.stack.child_set_property(c, "title", text), f"pane.{name}")
        self.show_all()
        self.refresh_notes()

    @staticmethod
    def _scrolled(child):
        out = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        out.add(child)
        return out

    # ---- contents -------------------------------------------------------------------------------

    def _contents(self):
        store = Gtk.TreeStore(str, int, float)  # title, page, top (-1: unknown)
        try:
            it = Poppler.IndexIter.new(self.owner.doc)
        except TypeError:  # how PyGObject reports a document without a table of contents
            it = None
        if it is not None:
            self._fill(store, None, it)
        if not len(store):
            empty = label(css="dim", wrap=True, xalign=0.5, justify=Gtk.Justification.CENTER, margin=16,
                          valign=Gtk.Align.CENTER)
            self.t(empty.set_text, "pane.contents.empty")
            return empty
        tree = Gtk.TreeView(model=store, headers_visible=False, activate_on_single_click=True, tooltip_column=-1)
        cell = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END)
        tree.append_column(Gtk.TreeViewColumn("", cell, text=0))
        tree.connect("row-activated", self._on_content)
        if len(store) == 1:
            tree.expand_row(Gtk.TreePath.new_first(), False)
        return self._scrolled(tree)

    def _fill(self, store, parent, it, depth=0):
        while True:
            action = it.get_action()
            target = None
            if action.type == Poppler.ActionType.GOTO_DEST:
                target = goto_target(self.owner.doc, action)
            page, top = target or (-1, None)
            row = store.append(parent, [(action.any.title or "").strip(), page, -1.0 if top is None else top])
            child = it.get_child()
            if child is not None and depth < 32:
                self._fill(store, row, child, depth + 1)
            if not it.next():
                return

    def _on_content(self, tree, path, _column):
        _title, page, top = tree.get_model()[path]
        if page >= 0:
            self.owner.view.goto_page(page, top if top >= 0 else None)

    # ---- notes ----------------------------------------------------------------------------------

    def refresh_notes(self):
        for row in self.notes.get_children():
            row.destroy()
        owner = self.owner
        entries = [(page, -1, None) for page in owner.annotations.bookmarks(owner.path)]
        entries += [(h["page"], h["start"], h) for h in owner.annotations.highlights(owner.path)]
        entries.sort(key=lambda e: e[:2])
        for page, _start, mark in entries:
            if page < owner.view.page_count:
                self.notes.add(self._note(page, mark))
        if not entries:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=16)
            box.add(label(tr("pane.notes.emptyTitle"), "doc-name", xalign=0.5))
            box.add(label(tr("pane.notes.emptyDesc"), "dim", xalign=0.5, wrap=True, justify=Gtk.Justification.CENTER))
            row = Gtk.ListBoxRow(activatable=False)
            row.add(box)
            self.notes.add(row)
        self.notes.show_all()

    def _note(self, page, mark):
        owner = self.owner
        row = Gtk.ListBoxRow()
        box = Gtk.Box(spacing=8, margin=8)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        kind = tr("notes.highlight" if mark else "notes.bookmark")
        text.add(label(f"{kind} · {tr('viewer.page', page + 1)}", "dim", ellipsize=ELLIPSIZE_END))
        if mark:
            text.add(label(" ".join(mark["text"].split()), wrap=True, lines=3, ellipsize=ELLIPSIZE_END, max_width_chars=20))
            row.go = lambda: owner.show_highlight(mark)
            delete = lambda *_: owner.remove_highlight(mark)  # noqa: E731
        else:
            row.go = lambda: owner.view.goto_page(page)
            delete = lambda *_: owner.toggle_bookmark(page)  # noqa: E731
        button = Gtk.Button(relief=Gtk.ReliefStyle.NONE, valign=Gtk.Align.CENTER, tooltip_text=tr("notes.delete"))
        button.set_image(image("edit-delete-symbolic"))
        button.connect("clicked", delete)
        box.pack_start(text, True, True, 0)
        box.pack_start(button, False, False, 0)
        row.add(box)
        return row

    def retranslate(self):
        self.retranslate_texts()
        self.refresh_notes()
