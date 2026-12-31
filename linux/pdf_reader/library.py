"""The Home tab: navigation, library lists and settings."""

import os
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, GLib, Gtk  # noqa: E402

from . import __version__, i18n  # noqa: E402
from .i18n import tr  # noqa: E402
from .store import cover_path  # noqa: E402
from .widgets import ELLIPSIZE_END, Translated, image, label  # noqa: E402

HOME_ITEMS = 8
RECENT_ITEMS = 50
THEMES = ("system", "light", "dark")
PAGES = (("home", "go-home-symbolic", "nav.home"),
         ("recent", "document-open-recent-symbolic", "nav.recent"),
         ("favorites", "starred-symbolic", "nav.favorites"),
         ("bookmarks", "user-bookmarks-symbolic", "nav.bookmarks"),
         ("all", "folder-documents-symbolic", "nav.all"),
         ("settings", ("emblem-system-symbolic", "preferences-system-symbolic"), "nav.settings"))


def human_size(n):
    if n < 1024:
        return tr("size.b", n)
    if n < 1024 * 1024:
        return tr("size.kb", round(n / 1024))
    return tr("size.mb", f"{n / 1048576:.1f}")


def progress_text(item):
    total = item.get("pages") or 0
    if total < 1:
        return tr("doc.notStarted")
    page = min(int(item.get("page", 0)), total - 1) + 1
    return tr("doc.progress", page, total, page * 100 // total)


class LibraryView(Gtk.Box, Translated):
    def __init__(self, window):
        Gtk.Box.__init__(self)
        Translated.__init__(self)
        self.window, self.library, self.settings = window, window.library, window.settings
        self.kind = "home"

        self.nav = Gtk.ListBox(selection_mode=Gtk.SelectionMode.BROWSE)
        self.nav.set_size_request(210, -1)
        self.nav.get_style_context().add_class("nav")
        for kind, icon, key in PAGES:
            row = Gtk.ListBoxRow()
            row.kind = kind
            box = Gtk.Box(spacing=12, margin=10)
            box.pack_start(image(icon), False, False, 0)
            text = label(ellipsize=ELLIPSIZE_END)
            self.t(text.set_text, key)
            box.pack_start(text, True, True, 0)
            row.add(box)
            self.nav.add(row)
        self.nav.connect("row-selected", lambda _l, row: row and self.show_kind(row.kind))
        self.pack_start(self.nav, False, False, 0)
        self.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=20)
        top = Gtk.Box(spacing=8)
        self.search = Gtk.SearchEntry()
        self.t(self.search.set_placeholder_text, "search.placeholder")
        self.search.connect("search-changed", lambda *_: self._on_search())
        self.search.connect("stop-search", lambda *_: self.search.set_text(""))
        open_btn = Gtk.Button()
        open_btn.get_style_context().add_class("suggested-action")
        self.t(open_btn.set_label, "toolbar.open")
        open_btn.connect("clicked", lambda *_: window.choose_file())
        top.pack_start(self.search, True, True, 0)
        top.pack_start(open_btn, False, False, 0)
        right.pack_start(top, False, False, 0)
        self.title = label(css="page-title")
        right.pack_start(self.title, False, False, 0)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroller.add(self.body)
        right.pack_start(scroller, True, True, 0)
        self.pack_start(right, True, True, 0)
        self.nav.select_row(self.nav.get_row_at_index(0))
        self.show_all()

    def retranslate(self):
        self.retranslate_texts()
        self.refresh()

    def show_kind(self, kind):
        self.kind = kind
        self.refresh()

    def focus_search(self):
        self.search.grab_focus()
        self.search.select_region(0, -1)

    def _on_search(self):
        if self.kind == "settings" and self.search.get_text():
            self.nav.select_row(self.nav.get_row_at_index(0))
        else:
            self.refresh()

    def refresh(self):
        for child in self.body.get_children():
            child.destroy()
        query = self.search.get_text().strip()
        if self.kind == "settings":
            self.title.set_text(tr("nav.settings"))
            self._settings()
        elif self.kind == "home" and not query:
            self.title.set_text(tr("nav.home"))
            self._home()
        else:
            kind = "all" if self.kind == "home" else self.kind  # searching from Home looks everywhere
            self.title.set_text(tr(f"lib.{kind}.title"))
            items = self.library.select(kind, query)
            self._list(items[:RECENT_ITEMS] if kind == "recent" else items, kind, query)
        self.body.show_all()

    # ---- lists ----------------------------------------------------------------------------------

    def _home(self):
        items = self.library.select("recent")
        last = next((i for i in items if os.path.isfile(i["path"])), None)
        if last:
            self.body.add(label(tr("home.continue"), "section"))
            card = Gtk.Box(spacing=16)
            card.get_style_context().add_class("card")
            card.pack_start(self._cover(last["path"], 120), False, False, 0)
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, valign=Gtk.Align.CENTER)
            text.add(label(os.path.basename(last["path"]), "section", ellipsize=ELLIPSIZE_END))
            text.add(label(progress_text(last), "dim"))
            if last.get("pages"):
                text.add(Gtk.ProgressBar(fraction=min((last.get("page", 0) + 1) / last["pages"], 1)))
            resume = Gtk.Button(label=tr("home.resume"), halign=Gtk.Align.START)
            resume.get_style_context().add_class("suggested-action")
            resume.connect("clicked", lambda *_: self.window.open_path(last["path"]))
            text.add(resume)
            card.pack_start(text, True, True, 0)
            self.body.add(card)
        drop = Gtk.Button(label=tr("home.drop"))
        drop.get_style_context().add_class("drop")
        drop.connect("clicked", lambda *_: self.window.choose_file())
        self.body.add(drop)
        if items:
            self.body.add(label(tr("home.recent"), "section"))
        self._list(items[:HOME_ITEMS], "recent", "")

    def _list(self, items, kind, query):
        if not items:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=40)
            if query:
                box.add(label(tr("find.none"), "section", xalign=0.5))
            else:
                box.add(label(tr(f"lib.{kind}.emptyTitle"), "section", xalign=0.5))
                box.add(label(tr(f"lib.{kind}.emptyDesc"), "dim", xalign=0.5, wrap=True))
            self.body.add(box)
            return
        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        rows.get_style_context().add_class("rows")
        rows.connect("row-activated", lambda _l, row: self.window.open_path(row.path))
        for item in items:
            rows.add(self._row(item))
        self.body.add(rows)

    @staticmethod
    def _cover(path, height):
        """The cached picture of the first page, or a document icon."""
        try:
            scale = 1 if height > 60 else 0.5
            pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(cover_path(path), int(192 * scale), height)
            return Gtk.Image.new_from_pixbuf(pixbuf)
        except GLib.Error:
            icon = Gtk.Image.new_from_icon_name("x-office-document-symbolic", Gtk.IconSize.DIALOG)
            icon.set_pixel_size(height // 2)
            return icon

    def _row(self, item):
        path = item["path"]
        row = Gtk.ListBoxRow()
        row.path = path
        row.set_tooltip_text(path)
        box = Gtk.Box(spacing=12, margin=8)
        cover = self._cover(path, 48)
        cover.set_size_request(48, 48)
        box.pack_start(cover, False, False, 0)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
        text.add(label(os.path.basename(path), "doc-name", ellipsize=ELLIPSIZE_END))
        opened = time.strftime("%d.%m.%Y %H:%M", time.localtime(item.get("opened", 0)))
        details = tr("doc.details", human_size(item.get("size", 0)), opened)
        text.add(label(f"{progress_text(item)}  ·  {details}", "dim", ellipsize=ELLIPSIZE_END))
        box.pack_start(text, True, True, 0)
        favorite = item.get("favorite")
        for icon, tip, handler in (
                ("starred-symbolic" if favorite else "non-starred-symbolic", "doc.toggleFavorite",
                 self.library.toggle_favorite),
                ("window-close-symbolic", "doc.remove", self.library.remove)):
            b = Gtk.Button(relief=Gtk.ReliefStyle.NONE, valign=Gtk.Align.CENTER, tooltip_text=tr(tip))
            b.set_image(image(icon))
            b.connect("clicked", lambda _b, h=handler: (h(path), self.window.library_changed()))
            box.pack_start(b, False, False, 0)
        row.add(box)
        if not os.path.isfile(path):
            row.set_opacity(0.5)
        return row

    # ---- settings -------------------------------------------------------------------------------

    def _settings(self):
        win = self.window

        def section(key):
            self.body.add(label(tr(key), "section"))

        def card(title, desc, widget):
            box = Gtk.Box(spacing=16)
            box.get_style_context().add_class("card")
            text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, valign=Gtk.Align.CENTER)
            text.add(label(title))
            text.add(label(desc, "dim", wrap=True))
            box.pack_start(text, True, True, 0)
            if widget:
                widget.set_valign(Gtk.Align.CENTER)
                box.pack_end(widget, False, False, 0)
            self.body.add(box)

        def combo(texts, active, handler):
            out = Gtk.ComboBoxText()
            for text in texts:
                out.append_text(text)
            out.set_active(active)
            # the change rebuilds this page, so it must not run inside the signal of the combo box
            out.connect("changed", lambda c: GLib.idle_add(lambda i: handler(i) and False, c.get_active()))
            return out

        def switch(active, handler):
            out = Gtk.Switch(active=active)
            out.connect("notify::active", lambda s, _p: handler(s.get_active()))
            return out

        def set_theme(index):
            self.settings["theme"] = THEMES[index]
            win.apply_settings()

        theme = self.settings["theme"]
        section("settings.appearance")
        card(tr("theme.title"), tr("theme.desc"), combo([tr(f"theme.{t}") for t in THEMES],
                                                        THEMES.index(theme) if theme in THEMES else 0, set_theme))
        section("settings.language")
        card(tr("language.title"), tr("language.desc"),
             combo([name for _code, name in i18n.LANGUAGES], i18n.CODES.index(i18n.current()),
                   lambda i: win.set_language(i18n.CODES[i])))
        section("settings.window")
        card(tr("window.fullscreen.title"), tr("window.fullscreen.desc"),
             switch(win.is_full, lambda on: on != win.is_full and win.toggle_fullscreen()))
        card(tr("window.remember.title"), tr("window.remember.desc"),
             switch(bool(self.settings["remember_window"]), lambda on: self.settings.__setitem__("remember_window", on)))
        reset = Gtk.Button(label=tr("window.reset.button"))
        reset.connect("clicked", lambda *_: win.reset_window())
        card(tr("window.reset.title"), tr("window.reset.desc"), reset)
        section("settings.about")
        card(tr("about.version", __version__), tr("about.desc"), None)
