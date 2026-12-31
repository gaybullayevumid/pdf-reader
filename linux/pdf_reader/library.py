"""The Home tab: navigation and library lists. Settings are a dialog of their own."""

import os
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Graphene, Gtk  # noqa: E402

from . import __version__, i18n  # noqa: E402
from .i18n import tr  # noqa: E402
from .store import cover_path  # noqa: E402
from .widgets import Translated, clear, first_icon, label, row_of  # noqa: E402

HOME_ITEMS = 12
RECENT_ITEMS = 50
THEMES = ("system", "light", "dark")
PAGES = (("home", "go-home-symbolic", "nav.home"),
         ("recent", "document-open-recent-symbolic", "nav.recent"),
         ("favorites", "starred-symbolic", "nav.favorites"),
         ("bookmarks", "user-bookmarks-symbolic", "nav.bookmarks"),
         ("all", "folder-documents-symbolic", "nav.all"))
SETTINGS_ICON = ("emblem-system-symbolic", "preferences-system-symbolic")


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


def cover(path, width, height):
    """The cached picture of the first page, or a document icon."""
    try:
        texture = Gdk.Texture.new_from_filename(cover_path(path))
        k = min((width - 8) / texture.get_width(), (height - 8) / texture.get_height())
        w, h = texture.get_width() * k, texture.get_height() * k
        snapshot = Gtk.Snapshot()  # gives the picture its size on screen, still sharp on a high resolution display
        snapshot.append_texture(texture, Graphene.Rect().init(0, 0, w, h))
        out = Gtk.Picture(paintable=snapshot.to_paintable(Graphene.Size().init(w, h)), can_shrink=False,
                          halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        out.add_css_class("cover")
        out = Gtk.CenterBox(center_widget=out)
    except GLib.Error:
        out = Gtk.Image(icon_name="x-office-document-symbolic", pixel_size=min(width, height) // 2)
        out.add_css_class("dim-label")
    out.set_size_request(width, height)
    return out


class LibraryView(Gtk.Box, Translated):
    def __init__(self, window):
        Gtk.Box.__init__(self)
        Translated.__init__(self)
        self.window, self.library, self.settings = window, window.library, window.settings
        self.kind = "home"
        self._build_header()

        self.nav = Gtk.ListBox(vexpand=True)
        self.nav.add_css_class("navigation-sidebar")
        for kind, icon, key in PAGES:
            row = self._nav_row(icon, key)
            row.kind = kind
            self.nav.append(row)
        self.nav.connect("row-selected", lambda _l, row: row and self.show_kind(row.kind))
        bottom = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        bottom.add_css_class("navigation-sidebar")
        bottom.append(self._nav_row(first_icon(SETTINGS_ICON), "nav.settings"))
        bottom.connect("row-activated", lambda *_: window.show_settings())

        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=24, margin_bottom=24,
                            margin_start=18, margin_end=18)
        self.scroller = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, hexpand=True, child=Adw.Clamp(
            child=self.body, maximum_size=920, tightening_threshold=700))
        self.split = Adw.OverlaySplitView(
            sidebar=row_of(self.nav, bottom, orientation=Gtk.Orientation.VERTICAL), content=self.scroller,
            min_sidebar_width=200, max_sidebar_width=250, hexpand=True)
        self.append(self.split)
        self.nav.select_row(self.nav.get_row_at_index(0))

    def _nav_row(self, icon, key):
        text = label(end=True)
        self.t(text.set_text, key)
        return Gtk.ListBoxRow(child=row_of(Gtk.Image(icon_name=icon), text, spacing=12))

    def _build_header(self):
        self.search = Gtk.SearchEntry(width_chars=34)
        self.t(self.search.set_placeholder_text, "search.placeholder")
        self.search.connect("search-changed", lambda *_: self.refresh())
        self.search.connect("stop-search", lambda *_: self.search.set_text(""))
        self.title_widget = self.search
        open_btn = Gtk.Button(action_name="win.open", focus_on_click=False)
        open_btn.add_css_class("suggested-action")
        self.t(open_btn.set_label, "toolbar.open")
        self.nav_btn = self.icon_button("sidebar-show-symbolic", "viewer.sidePane")
        self.nav_btn.connect("clicked", lambda *_: self.split.set_show_sidebar(not self.split.get_show_sidebar()))
        self.nav_btn.set_visible(False)
        self.header_start = row_of(self.nav_btn, open_btn, spacing=6)
        self.header_end = row_of(self.icon_button("view-fullscreen-symbolic", "toolbar.fullscreen.tip", "win.fullscreen"))

    def apply_settings(self):
        narrow = self.window.narrow
        self.split.set_collapsed(narrow)
        self.split.set_show_sidebar(not narrow)
        self.nav_btn.set_visible(narrow)

    def retranslate(self):
        self.retranslate_texts()
        self.refresh()

    def show_kind(self, kind):
        self.kind = kind
        self.refresh()
        if self.window.narrow:
            self.split.set_show_sidebar(False)

    def focus_search(self):
        self.search.grab_focus()
        self.search.select_region(0, -1)

    def refresh(self):
        clear(self.body)
        query = self.search.get_text().strip()
        if self.kind == "home" and not query:
            self._home()
            return
        kind = "all" if self.kind == "home" else self.kind  # searching from Home looks everywhere
        items = self.library.select(kind, query)
        items = items[:RECENT_ITEMS] if kind == "recent" else items
        if items:
            self.body.append(label(tr(f"lib.{kind}.title"), "title-1", margin_bottom=6))
            self._list(items)
        elif query:
            self._empty("edit-find-symbolic", tr("find.none"), "")
        else:
            self._empty(dict((k, icon) for k, icon, _key in PAGES)[kind], tr(f"lib.{kind}.emptyTitle"),
                        tr(f"lib.{kind}.emptyDesc"))

    # ---- pages ----------------------------------------------------------------------------------

    def _empty(self, icon, title, description):
        self.body.append(Adw.StatusPage(icon_name=icon, title=GLib.markup_escape_text(title),
                                        description=GLib.markup_escape_text(description), vexpand=True))

    def _home(self):
        items = self.library.select("recent")
        if not items:
            page = Adw.StatusPage(icon_name="pdf-reader", title=tr("home.drop"), vexpand=True,
                                  description=GLib.markup_escape_text(tr("lib.all.emptyDesc")))
            button = Gtk.Button(label=tr("toolbar.open"), action_name="win.open", halign=Gtk.Align.CENTER)
            button.add_css_class("pill")
            button.add_css_class("suggested-action")
            page.set_child(button)
            self.body.append(page)
            return
        last = next((i for i in items if os.path.isfile(i["path"])), None)
        if last:
            self.body.append(label(tr("home.continue"), "title-2"))
            self.body.append(self._continue_card(last))
        self.body.append(label(tr("home.recent"), "title-2", margin_top=12))
        grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, column_spacing=12, row_spacing=12, homogeneous=True,
                           min_children_per_line=2, max_children_per_line=6, activate_on_single_click=True)
        for item in items[:HOME_ITEMS]:
            grid.append(self._tile(item))
        grid.connect("child-activated", lambda _g, child: self.window.open_path(child.path))
        self.body.append(grid)

    def _continue_card(self, item):
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, valign=Gtk.Align.CENTER, hexpand=True)
        text.append(label(os.path.basename(item["path"]), "title-3", end=True))
        text.append(label(progress_text(item), "dim-label"))
        if item.get("pages"):
            text.append(Gtk.ProgressBar(fraction=min((item.get("page", 0) + 1) / item["pages"], 1)))
        resume = Gtk.Button(label=tr("home.resume"), halign=Gtk.Align.START, margin_top=4)
        resume.add_css_class("pill")
        resume.add_css_class("suggested-action")
        resume.connect("clicked", lambda *_: self.window.open_path(item["path"]))
        text.append(resume)
        card = row_of(cover(item["path"], 110, 150), text, spacing=20)
        card.add_css_class("card")
        card.add_css_class("padded")
        return card

    def _tile(self, item):
        path = item["path"]
        child = Gtk.FlowBoxChild(tooltip_text=path)
        child.path = path
        child.add_css_class("tile")
        child.set_child(row_of(
            cover(path, 120, 150),
            label(os.path.basename(path), "heading", end=True, xalign=0.5, max_width_chars=14),
            label(tr("doc.pageOf", item.get("page", 0) + 1, item["pages"]) if item.get("pages") else tr("doc.notStarted"),
                  "dim-label", "caption", end=True, xalign=0.5, max_width_chars=14),
            orientation=Gtk.Orientation.VERTICAL, spacing=6))
        if not os.path.isfile(path):
            child.set_opacity(0.5)
        return child

    def _list(self, items):
        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        rows.add_css_class("boxed-list")
        rows.connect("row-activated", lambda _l, row: self.window.open_path(row.path))
        for item in items:
            rows.append(self._row(item))
        self.body.append(rows)

    def _row(self, item):
        path = item["path"]
        opened = time.strftime("%d.%m.%Y %H:%M", time.localtime(item.get("opened", 0)))
        row = Adw.ActionRow(use_markup=False, title=os.path.basename(path), activatable=True, tooltip_text=path,
                            title_lines=1, subtitle_lines=2,
                            subtitle=f"{progress_text(item)}\n" +
                                     tr("doc.details", human_size(item.get("size", 0)), opened))
        row.path = path
        row.add_prefix(cover(path, 44, 56))
        favorite = item.get("favorite")
        for icon, tip, handler in (
                ("starred-symbolic" if favorite else "non-starred-symbolic", "doc.toggleFavorite",
                 self.library.toggle_favorite),
                ("window-close-symbolic", "doc.remove", self.library.remove)):
            b = Gtk.Button(icon_name=icon, valign=Gtk.Align.CENTER, tooltip_text=tr(tip))
            b.add_css_class("flat")
            b.connect("clicked", lambda _b, h=handler: (h(path), self.window.library_changed()))
            row.add_suffix(b)
        if not os.path.isfile(path):
            row.set_opacity(0.5)
        return row


class SettingsDialog(Adw.PreferencesDialog):
    def __init__(self, window):
        super().__init__(title=tr("settings.title"), search_enabled=False)
        settings = window.settings
        page = Adw.PreferencesPage()
        self.add(page)

        def group(key, *rows):
            out = Adw.PreferencesGroup(title=GLib.markup_escape_text(tr(key)))
            for row in rows:
                out.add(row)
            page.add(out)

        def combo(title, desc, texts, active, handler):
            row = Adw.ComboRow(title=tr(title), subtitle=tr(desc), model=Gtk.StringList.new(texts), selected=active)
            row.connect("notify::selected", lambda r, _p: handler(r.get_selected()))
            return row

        def switch(title, desc, active, handler):
            row = Adw.SwitchRow(title=tr(title), subtitle=tr(desc), active=active)
            row.connect("notify::active", lambda r, _p: handler(r.get_active()))
            return row

        def set_theme(index):
            settings["theme"] = THEMES[index]
            window.apply_settings()

        def set_language(index):
            window.set_language(i18n.CODES[index])
            self.force_close()
            window.show_settings()  # again, in the new language

        theme = settings["theme"] if settings["theme"] in THEMES else "system"
        group("settings.appearance", combo("theme.title", "theme.desc", [tr(f"theme.{t}") for t in THEMES],
                                           THEMES.index(theme), set_theme))
        group("settings.language", combo("language.title", "language.desc", [name for _code, name in i18n.LANGUAGES],
                                         i18n.CODES.index(i18n.current()), set_language))
        reset = Gtk.Button(label=tr("window.reset.button"), valign=Gtk.Align.CENTER)
        reset.connect("clicked", lambda *_: window.reset_window())
        reset_row = Adw.ActionRow(title=tr("window.reset.title"), subtitle=tr("window.reset.desc"))
        reset_row.add_suffix(reset)
        group("settings.window",
              switch("window.fullscreen.title", "window.fullscreen.desc", window.is_fullscreen(),
                     lambda on: on != window.is_fullscreen() and window.toggle_fullscreen()),
              switch("window.remember.title", "window.remember.desc", bool(settings["remember_window"]),
                     lambda on: settings.__setitem__("remember_window", on)), reset_row)
        group("settings.about", Adw.ActionRow(title=tr("about.version", __version__), subtitle=tr("about.desc")))
