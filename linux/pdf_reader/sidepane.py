"""The side pane of a document: page thumbnails, table of contents and notes."""

import math

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Poppler", "0.18")
from gi.repository import Adw, Gio, GLib, GObject, Gtk, Poppler  # noqa: E402

from .i18n import tr  # noqa: E402
from .viewer import goto_target, page_texture  # noqa: E402
from .widgets import Translated, clear, label  # noqa: E402

THUMB_W, THUMB_H = 130, 170
MAX_THUMBS = 200


class Thumbnails(Gtk.ScrolledWindow):
    """Page pictures. The list view creates rows only for the visible pages; their pictures are rendered when idle."""

    __gsignals__ = {"page-activated": (GObject.SignalFlags.RUN_FIRST, None, (int,))}

    def __init__(self, doc):
        super().__init__(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        self.doc = doc
        self.current, self.rotation, self.night = 0, 0, False
        self._cache = {}
        self._bound = {}  # page -> picture
        self._render_id = 0
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._on_setup)
        factory.connect("bind", self._on_bind)
        factory.connect("unbind", self._on_unbind)
        model = Gtk.StringList.new([str(i + 1) for i in range(doc.get_n_pages())])
        self.selection = Gtk.SingleSelection(model=model)
        self.list = Gtk.ListView(model=self.selection, factory=factory, single_click_activate=False)
        self.list.add_css_class("navigation-sidebar")
        self.selection.connect("notify::selected", self._on_selected)
        self.list.connect("activate", lambda _l, page: self.emit("page-activated", page))
        self.set_child(self.list)
        self.connect("map", lambda *_: GLib.idle_add(self.reveal))

    def close(self):
        if self._render_id:
            GLib.source_remove(self._render_id)
            self._render_id = 0
        self.doc = None

    def _on_setup(self, _f, item):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=6, margin_bottom=6)
        picture = Gtk.Picture(width_request=THUMB_W, height_request=THUMB_H, halign=Gtk.Align.CENTER)
        box.append(picture)
        box.append(label("", "caption", "numeric", xalign=0.5))
        item.set_child(box)

    def _on_bind(self, _f, item):
        page = item.get_position()
        picture = item.get_child().get_first_child()
        item.get_child().get_last_child().set_text(str(page + 1))
        self._bound[page] = picture
        picture.set_paintable(self._cache.get(page))
        self._queue()

    def _on_unbind(self, _f, item):
        picture = item.get_child().get_first_child()
        for page in [p for p, shown in self._bound.items() if shown is picture]:
            del self._bound[page]

    def _on_selected(self, *_):
        page = self.selection.get_selected()
        if page != self.current and page != Gtk.INVALID_LIST_POSITION:
            self.emit("page-activated", page)

    def update(self, current, rotation, night):
        if (rotation, night) != (self.rotation, self.night):
            self.rotation, self.night = rotation, night
            self._cache.clear()
            self._queue()
        if current != self.current:
            self.current = current
            self.selection.set_selected(current)
            self.reveal()

    def reveal(self):
        if self.doc and self.get_mapped():
            self.list.scroll_to(self.current, Gtk.ListScrollFlags.NONE, None)
        return False

    def _queue(self):
        if not self._render_id and self.doc:
            self._render_id = GLib.idle_add(self._render_next, priority=GLib.PRIORITY_LOW)

    def _render_next(self):
        page = next((p for p in sorted(self._bound) if p not in self._cache), None)
        if page is None:
            self._render_id = 0
            return False
        try:
            p = self.doc.get_page(page)
            w, h = p.get_size()
            if self.rotation % 180:
                w, h = h, w
            k = min(THUMB_W / w, THUMB_H / h) * self.get_scale_factor()
            self._cache[page] = page_texture(p, math.ceil(w * k), math.ceil(h * k), self.rotation, self.night)
        except Exception:  # shown without a picture
            self._cache[page] = None
        self._bound[page].set_paintable(self._cache[page])
        if len(self._cache) > MAX_THUMBS:
            old = next((p for p in self._cache if p not in self._bound), None)
            if old is not None:
                del self._cache[old]
        return True


class Heading(GObject.Object):
    """An entry of the table of contents."""

    def __init__(self, title, target):
        super().__init__()
        self.title = title
        self.page, self.top = target or (None, None)
        self.children = None


class SidePane(Gtk.Box, Translated):
    """`owner` is the document view: it provides doc, path, view, annotations and changes to notes."""

    TABS = ("pages", "contents", "notes")

    def __init__(self, owner):
        Gtk.Box.__init__(self, orientation=Gtk.Orientation.VERTICAL)
        Translated.__init__(self)
        self.owner = owner
        self.stack = Gtk.Stack(vexpand=True)
        self.append(Gtk.StackSwitcher(stack=self.stack, margin_top=6, margin_bottom=6, margin_start=6, margin_end=6,
                                      halign=Gtk.Align.CENTER))
        self.append(self.stack)
        self.thumbs = Thumbnails(owner.doc)
        self.thumbs.connect("page-activated", lambda _w, page: owner.view.goto_page(page))
        self.notes = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.notes.add_css_class("navigation-sidebar")
        self.notes.connect("row-activated", lambda _l, row: row.go())
        self.no_notes = Adw.StatusPage(icon_name="user-bookmarks-symbolic")
        self.no_notes.add_css_class("compact")
        self.t(self.no_notes.set_title, "pane.notes.emptyTitle")
        self.t(self.no_notes.set_description, "pane.notes.emptyDesc")
        self.notes_stack = Gtk.Stack()
        self.notes_stack.add_named(self._scrolled(self.notes), "list")
        self.notes_stack.add_named(self.no_notes, "empty")
        for name, child in zip(self.TABS, (self.thumbs, self._contents(), self.notes_stack)):
            self.t(self.stack.add_titled(child, name, "").set_title, f"pane.{name}")
        self.refresh_notes()

    @staticmethod
    def _scrolled(child):
        return Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=child)

    # ---- contents -------------------------------------------------------------------------------

    def _contents(self):
        try:
            it = Poppler.IndexIter.new(self.owner.doc)
        except TypeError:  # how PyGObject reports a document without a table of contents
            it = None
        root = self._headings(it) if it is not None else None
        if not root:
            empty = Adw.StatusPage(icon_name="view-list-symbolic")
            empty.add_css_class("compact")
            self.t(empty.set_description, "pane.contents.empty")
            return empty
        tree = Gtk.TreeListModel.new(root, False, len(root) == 1, lambda heading: heading.children)
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._on_heading_setup)
        factory.connect("bind", self._on_heading_bind)
        view = Gtk.ListView(model=Gtk.NoSelection(model=tree), factory=factory, single_click_activate=True)
        view.add_css_class("navigation-sidebar")
        view.connect("activate", self._on_heading)
        return self._scrolled(view)

    def _headings(self, it, depth=0):
        store = Gio.ListStore(item_type=Heading)
        while True:
            action = it.get_action()
            target = goto_target(self.owner.doc, action) if action.type == Poppler.ActionType.GOTO_DEST else None
            heading = Heading((action.any.title or "").strip(), target)
            child = it.get_child()
            if child is not None and depth < 32:
                heading.children = self._headings(child, depth + 1)
            store.append(heading)
            if not it.next():
                return store

    @staticmethod
    def _on_heading_setup(_f, item):
        item.set_child(Gtk.TreeExpander(child=label(end=True)))

    @staticmethod
    def _on_heading_bind(_f, item):
        row, expander = item.get_item(), item.get_child()
        expander.set_list_row(row)
        expander.get_child().set_text(row.get_item().title)
        expander.set_tooltip_text(row.get_item().title)

    def _on_heading(self, view, position):
        heading = view.get_model().get_item(position).get_item()
        if heading.page is not None:
            self.owner.view.goto_page(heading.page, heading.top)

    # ---- notes ----------------------------------------------------------------------------------

    def refresh_notes(self):
        clear(self.notes)
        owner = self.owner
        entries = [(page, -1, None) for page in owner.annotations.bookmarks(owner.path)]
        entries += [(h["page"], h["start"], h) for h in owner.annotations.highlights(owner.path)]
        entries = sorted((e for e in entries if e[0] < owner.view.page_count), key=lambda e: e[:2])
        for page, _start, mark in entries:
            self.notes.append(self._note(page, mark))
        self.notes_stack.set_visible_child_name("list" if entries else "empty")

    def _note(self, page, mark):
        owner = self.owner
        row = Gtk.ListBoxRow()
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, spacing=2, valign=Gtk.Align.CENTER)
        kind = tr("notes.highlight" if mark else "notes.bookmark")
        text.append(label(f"{kind} · {tr('viewer.page', page + 1)}", "dim-label", "caption", end=True))
        if mark:
            text.append(label(" ".join(mark["text"].split()), wrap=True, lines=3, end=True))
            row.go = lambda: owner.show_highlight(mark)
        else:
            row.go = lambda: owner.view.goto_page(page)
        button = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER, tooltip_text=tr("notes.delete"))
        button.add_css_class("flat")
        button.connect("clicked", lambda *_: owner.remove_highlight(mark) if mark else owner.toggle_bookmark(page))
        box = Gtk.Box(spacing=6)
        box.append(text)
        box.append(button)
        row.set_child(box)
        return row

    def retranslate(self):
        self.retranslate_texts()
        self.refresh_notes()

    def close(self):
        self.thumbs.close()
