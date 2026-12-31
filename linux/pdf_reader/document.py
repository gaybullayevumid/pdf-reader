"""One open document: toolbar, find bar, side pane, page view and status bar."""

import os

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from . import core  # noqa: E402
from .i18n import tr  # noqa: E402
from .sidepane import SidePane  # noqa: E402
from .store import cover_path  # noqa: E402
from .viewer import PdfView, render_page  # noqa: E402
from .widgets import ELLIPSIZE_END, Translated, image, label  # noqa: E402

ZOOMS = (50, 75, 100, 125, 150, 200, 300, 400)
SAFE_LINKS = ("http://", "https://", "mailto:")


class DocumentView(Gtk.Box, Translated):
    def __init__(self, window, doc, path, item, protected=False):
        Gtk.Box.__init__(self, orientation=Gtk.Orientation.VERTICAL)
        Translated.__init__(self)
        self.window, self.doc, self.path = window, doc, path
        self.settings, self.library, self.annotations = window.settings, window.library, window.annotations
        self._save_id = self._search_id = self._hint_id = 0
        self._query = ""
        self._found = []  # matches in document order
        self._syncing = False

        self.view = PdfView(doc, lambda page: self.annotations.highlights(self.path, page))
        self.view.restore(item.get("page", 0), item.get("zoom"), item.get("fit", "width"),
                          item.get("mode", core.CONTINUOUS), item.get("rotation", 0))
        self.toolbar = self._build_toolbar()
        self.find_bar = self._build_find()
        self.pane = SidePane(self)
        self.status = self._build_status()

        overlay = Gtk.Overlay()
        overlay.add(self.view)
        self.hint = Gtk.Revealer(halign=Gtk.Align.CENTER, valign=Gtk.Align.END, margin_bottom=24,
                                 transition_type=Gtk.RevealerTransitionType.CROSSFADE)
        self.hint_label = label(css="hint", wrap=True, max_width_chars=60)
        self.hint.add(self.hint_label)
        overlay.add_overlay(self.hint)
        overlay.set_overlay_pass_through(self.hint, True)

        self.paned = Gtk.Paned()
        self.paned.pack1(self.pane, False, False)
        self.paned.pack2(overlay, True, False)
        for child, grow in ((self.toolbar, False), (self.find_bar, False), (self.paned, True), (self.status, False)):
            self.pack_start(child, grow, True, 0)
        self.show_all()
        self.find_bar.hide()

        self.view.connect("page-changed", lambda *_: self._sync())
        self.view.connect("view-changed", lambda *_: self._sync())
        self.view.connect("link-activated", self._on_link)
        self.view.connect("context-menu", self._on_context_menu)
        self.pane.stack.set_visible_child_name(
            self.settings["side_tab"] if self.settings["side_tab"] in SidePane.TABS else "pages")
        self.pane.stack.connect("notify::visible-child-name", self._on_side_tab)
        self.connect("destroy", self._on_destroy)
        self.apply_settings()
        self._sync()
        if not protected:  # the picture of a protected document is not left on the disk
            GLib.idle_add(self._save_cover)

    # ---- UI -------------------------------------------------------------------------------------

    def _build_toolbar(self):
        bar = Gtk.Box(spacing=2, margin=4)
        v = self.view

        def group(*widgets, end=False):
            box = Gtk.Box(spacing=2)
            for w in widgets:
                box.pack_start(w, False, False, 0)
            bar.pack_end(box, False, False, 0) if end else bar.pack_start(box, False, False, 0)
            return box

        self.pane_btn = self.icon_button(("sidebar-show-symbolic", "view-list-symbolic"), "viewer.sidePane.tip",
                                         self.toggle_pane, toggle=True)
        self.fav_btn = self.icon_button("non-starred-symbolic", "viewer.favorite", self.toggle_favorite)
        group(self.pane_btn, self.fav_btn)

        self.page_entry = Gtk.Entry(width_chars=4, max_width_chars=5, xalign=1.0)
        self.page_entry.connect("activate", self._on_page_entry)
        self.page_entry.connect("focus-out-event", lambda *_: self._sync() or False)
        self.t(self.page_entry.set_tooltip_text, "viewer.gotoPage")
        self.page_total = label(margin_start=4, margin_end=4)
        self.zoom_btn = Gtk.MenuButton(relief=Gtk.ReliefStyle.NONE)
        self.zoom_label = label(width_chars=5, xalign=0.5)
        self.zoom_btn.add(self.zoom_label)
        self.t(self.zoom_btn.set_tooltip_text, "viewer.zoom")
        self.zoom_btn.set_popup(self._zoom_menu())
        center = Gtk.Box(spacing=2)
        for w in (self.icon_button("go-up-symbolic", "viewer.previous.tip", lambda: v.step_page(-1)),
                  self.icon_button("go-down-symbolic", "viewer.next.tip", lambda: v.step_page(1)),
                  self.page_entry, self.page_total,
                  self.icon_button("zoom-out-symbolic", "viewer.zoomOut", lambda: v.zoom_by(1 / 1.2)),
                  self.zoom_btn,
                  self.icon_button("zoom-in-symbolic", "viewer.zoomIn", lambda: v.zoom_by(1.2))):
            center.pack_start(w, False, False, 0)
        bar.set_center_widget(center)

        self.mark_btn = self.icon_button("user-bookmarks-symbolic", "viewer.bookmark.tip", self.toggle_bookmark)
        more = Gtk.MenuButton(relief=Gtk.ReliefStyle.NONE)
        more.set_image(image("view-more-symbolic"))
        more.set_popup(self._more_menu())
        group(self.icon_button("edit-find-symbolic", "viewer.find.tip", self.open_find),
              self.icon_button(("document-edit-symbolic", "edit-symbolic", "accessories-text-editor-symbolic"),
                               "viewer.highlight.tip", self.toggle_highlight),
              self.mark_btn,
              self.icon_button("object-rotate-right-symbolic", "viewer.rotate.tip", v.rotate),
              more, end=True)
        return bar

    def _menu(self, entries):
        """A menu from (key or text, handler) pairs; None is a separator."""
        menu = Gtk.Menu()
        for entry in entries:
            if entry is None:
                menu.append(Gtk.SeparatorMenuItem())
                continue
            text, handler = entry
            item = Gtk.MenuItem(label=text)
            if "." in text:
                self.t(item.set_label, text)
            item.connect("activate", lambda _i, h=handler: h())
            menu.append(item)
        menu.show_all()
        return menu

    def _zoom_menu(self):
        v = self.view
        return self._menu([("viewer.fitWidth", lambda: v.set_fit("width")), ("viewer.fitPage", lambda: v.set_fit("page")),
                           None] + [(f"{z}%", lambda z=z: v.set_zoom(z / 100)) for z in ZOOMS])

    def _more_menu(self):
        return self._menu([("viewer.print", self.print_document), None,
                           ("viewer.openLocation", self.show_in_folder), ("viewer.copyPath", self.copy_path), None,
                           ("toolbar.fullscreen", self.window.toggle_fullscreen),
                           ("viewer.closeDocument", lambda: self.window.close_document(self))])

    def _build_find(self):
        bar = Gtk.Box(spacing=4, margin=6, halign=Gtk.Align.END)
        self.find_entry = Gtk.SearchEntry(width_chars=28)
        self.t(self.find_entry.set_placeholder_text, "find.placeholder")
        self.find_entry.connect("search-changed", lambda *_: self._search())
        self.find_entry.connect("key-press-event", self._on_find_key)
        self.find_count = label(css="dim", width_chars=10, xalign=0.5)
        for w in (self.find_entry, self.find_count,
                  self.icon_button("go-up-symbolic", "find.previous", lambda: self.step_match(-1)),
                  self.icon_button("go-down-symbolic", "find.next", lambda: self.step_match(1)),
                  self.icon_button("window-close-symbolic", "find.close", self.close_find)):
            bar.pack_start(w, False, False, 0)
        return bar

    def _build_status(self):
        bar = Gtk.Box(spacing=8, margin_start=10, margin_end=6)
        self.status_page = label(css="dim")
        self.progress = Gtk.ProgressBar(valign=Gtk.Align.CENTER)
        self.progress.set_size_request(120, -1)
        self.t(self.progress.set_tooltip_text, "status.progress")
        bar.pack_start(self.status_page, False, False, 0)
        bar.pack_start(self.progress, False, False, 0)
        self.night_btn = self.icon_button("weather-clear-night-symbolic", "status.night.tip", self._on_night, toggle=True)
        bar.pack_end(self.night_btn, False, False, 0)
        self.mode_btns = {}
        icons = {core.SINGLE: ("view-paged-symbolic", "x-office-document-symbolic"),
                 core.CONTINUOUS: ("view-continuous-symbolic", "view-list-symbolic"),
                 core.TWO: ("view-dual-symbolic", "view-grid-symbolic")}
        for mode in reversed(core.MODES):
            b = self.icon_button(icons[mode], f"status.{mode}", lambda m=mode: self._on_mode(m), toggle=True)
            self.mode_btns[mode] = b
            bar.pack_end(b, False, False, 0)
        return bar

    def retranslate(self):
        self.retranslate_texts()
        self.pane.retranslate()
        self._sync()
        self._update_count()

    # ---- state ----------------------------------------------------------------------------------

    def _sync(self):
        """Brings every control in line with the view and schedules saving the reading position."""
        v = self.view
        self._syncing = True
        page, total = v.current + 1, v.page_count
        self.page_entry.set_text(str(page))
        self.page_total.set_text(f"/ {total}")
        self.zoom_label.set_text(f"{round(v.zoom * 100)}%")
        self.status_page.set_text(tr("doc.progress", page, total, page * 100 // total))
        self.progress.set_fraction(page / total)
        for mode, button in self.mode_btns.items():
            button.set_active(mode == v.mode)
        self.night_btn.set_active(self.settings["night"])
        self.pane_btn.set_active(self.settings["side_pane"])
        favorite = bool((self.library.get(self.path) or {}).get("favorite"))
        self.fav_btn.set_image(image("starred-symbolic" if favorite else "non-starred-symbolic"))
        self.fav_btn.set_tooltip_text(tr("viewer.unfavorite" if favorite else "viewer.favorite"))
        marked = v.current in self.annotations.bookmarks(self.path)
        self.mark_btn.set_tooltip_text(tr("viewer.removeBookmark.tip" if marked else "viewer.bookmark.tip"))
        style = self.mark_btn.get_style_context()
        style.add_class("marked") if marked else style.remove_class("marked")
        self.pane.thumbs.update(v.current, v.rotation, v.night)
        self._syncing = False
        if not self._save_id:
            self._save_id = GLib.timeout_add(1000, self._save_later)

    def _save_later(self):
        self._save_id = 0
        self.save()
        return False

    def save(self):
        v = self.view
        self.library.set_view(self.path, page=v.current, pages=v.page_count, zoom=round(v.zoom, 4),
                              fit=v.fit or "", mode=v.mode, rotation=v.rotation)

    def _save_cover(self):
        target = cover_path(self.path)
        try:
            if os.path.exists(target) and os.path.getmtime(target) >= os.path.getmtime(self.path):
                return False
            page = self.doc.get_page(0)
            w, h = page.get_size()
            k = 192 / max(w, h)
            os.makedirs(os.path.dirname(target), mode=0o700, exist_ok=True)
            render_page(page, w * k, h * k).write_to_png(target)
        except Exception:  # only decoration
            pass
        return False

    def _on_destroy(self, *_):
        for name in ("_save_id", "_search_id", "_hint_id"):
            if getattr(self, name):
                GLib.source_remove(getattr(self, name))
                setattr(self, name, 0)

    def apply_settings(self):
        """Applies what all documents share: night mode, theme, side pane and full screen."""
        full = self.window.is_full
        self.view.set_colors(self.settings["night"], self.window.is_dark())
        self.pane.set_visible(self.settings["side_pane"] and not full)
        self.toolbar.set_visible(not full)
        self.status.set_visible(not full)
        self._sync()

    def show_hint(self, key):
        self.hint_label.set_text(tr(key))
        self.hint.set_reveal_child(True)
        if self._hint_id:
            GLib.source_remove(self._hint_id)
        self._hint_id = GLib.timeout_add(3500, self._hide_hint)

    def _hide_hint(self):
        self._hint_id = 0
        self.hint.set_reveal_child(False)
        return False

    # ---- commands -------------------------------------------------------------------------------

    def toggle_pane(self):
        if not self._syncing:
            self.settings["side_pane"] = not self.settings["side_pane"]
            self.window.apply_settings()

    def _on_side_tab(self, stack, _param):
        self.settings["side_tab"] = stack.get_visible_child_name() or "pages"

    def _on_night(self):
        if not self._syncing:
            self.settings["night"] = self.night_btn.get_active()
            self.window.apply_settings()

    def _on_mode(self, mode):
        if not self._syncing:
            self.view.set_mode(mode)
            self._sync()  # a click on the active mode must not switch its button off

    def _on_page_entry(self, entry):
        try:
            self.view.goto_page(int(entry.get_text()) - 1)
        except ValueError:
            pass
        self._sync()
        self.view.area.grab_focus()

    def toggle_favorite(self):
        self.library.toggle_favorite(self.path)
        self._sync()

    def toggle_bookmark(self, page=None):
        added = self.annotations.toggle_bookmark(self.path, self.view.current if page is None else page)
        if added:
            self.show_hint("viewer.bookmarkAdded")
        self.pane.refresh_notes()
        self._sync()

    def selection_highlighted(self):
        ranges = self.view.selection()
        return bool(ranges) and all(self.annotations.is_highlighted(self.path, *r) for r in ranges)

    def toggle_highlight(self):
        ranges = self.view.selection()
        if not ranges:
            return self.show_hint("viewer.highlight.hint")
        if self.selection_highlighted():
            for r in ranges:
                self.annotations.unhighlight(self.path, *r)
            self.show_hint("viewer.highlight.removed")
        else:
            for page, start, end in ranges:
                text = self.view.text(page).text
                self.annotations.highlight(self.path, page, start, end, lambda a, b, t=text: t[a:b])
        self.view.clear_selection()
        self.pane.refresh_notes()

    def remove_highlight(self, mark):
        self.annotations.unhighlight(self.path, mark["page"], mark["start"], mark["end"])
        self.pane.refresh_notes()
        self.view.area.queue_draw()

    def show_highlight(self, mark):
        current = self.view.current_match
        self.view.show_match((mark["page"], mark["start"], mark["end"]))
        self.view.current_match = current

    def copy(self):
        text = self.view.selected_text()
        if text:
            self._to_clipboard(text)

    @staticmethod
    def _to_clipboard(text):
        clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        clipboard.set_text(text, -1)
        clipboard.store()

    def copy_path(self):
        self._to_clipboard(self.path)
        self.show_hint("viewer.pathCopied")

    def show_in_folder(self):
        """Selects the file in the file manager, or opens the folder when that is not supported."""
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            bus.call_sync("org.freedesktop.FileManager1", "/org/freedesktop/FileManager1",
                          "org.freedesktop.FileManager1", "ShowItems",
                          GLib.Variant("(ass)", ([GLib.filename_to_uri(self.path, None)], "")),
                          None, Gio.DBusCallFlags.NONE, 5000, None)
        except GLib.Error:
            self._open_uri(GLib.filename_to_uri(os.path.dirname(self.path), None))

    def _open_uri(self, uri):
        try:
            Gtk.show_uri_on_window(self.window, uri, Gdk.CURRENT_TIME)
        except GLib.Error as e:
            self.window.message(e.message)

    def _on_link(self, _v, uri):
        if uri and uri.lower().startswith(SAFE_LINKS):  # a document must not start other programs
            self._open_uri(uri)

    def _on_context_menu(self, _v, ev, page, caret):
        menu = Gtk.Menu(attach_widget=self.view)
        selected = self.view.has_selection
        removes = selected and self.selection_highlighted()

        def add(key, handler, enabled=True):
            item = Gtk.MenuItem(label=tr(key), sensitive=enabled)
            item.connect("activate", lambda *_: handler())
            menu.append(item)
        add("viewer.copy", self.copy, selected)
        add("viewer.selectAll", self.view.select_all)
        add("viewer.removeHighlight" if removes else "viewer.highlight", self.toggle_highlight, selected)
        under = next((h for h in self.annotations.highlights(self.path, page) if h["start"] <= caret <= h["end"]), None)
        if under and not removes:
            add("viewer.removeHighlight", lambda: self.remove_highlight(under))
        menu.connect("deactivate", lambda m: GLib.idle_add(m.destroy))
        menu.show_all()
        menu.popup_at_pointer(ev)

    # ---- printing -------------------------------------------------------------------------------

    def print_operation(self):
        op = Gtk.PrintOperation(n_pages=self.view.page_count, current_page=self.view.current, unit=Gtk.Unit.POINTS,
                                use_full_page=True, job_name=os.path.basename(self.path), embed_page_setup=True)
        op.connect("request-page-setup", self._on_page_setup)
        op.connect("draw-page", self._on_print_page)
        return op

    def _on_page_setup(self, _op, _ctx, index, setup):
        w, h = self.view.base_sizes[index]
        setup.set_orientation(Gtk.PageOrientation.LANDSCAPE if w > h else Gtk.PageOrientation.PORTRAIT)

    def _on_print_page(self, _op, ctx, index):
        cr = ctx.get_cairo_context()
        w, h = self.view.base_sizes[index]
        scale = min(ctx.get_width() / w, ctx.get_height() / h)
        cr.translate((ctx.get_width() - w * scale) / 2, (ctx.get_height() - h * scale) / 2)
        cr.scale(scale, scale)
        self.doc.get_page(index).render_for_printing(cr)

    def print_document(self):
        try:
            self.print_operation().run(Gtk.PrintOperationAction.PRINT_DIALOG, self.window)
        except GLib.Error:
            self.window.message(tr("viewer.print.failed"))

    # ---- find -----------------------------------------------------------------------------------

    def open_find(self):
        self.find_bar.show()
        picked = self.view.selection()
        if len(picked) == 1:
            text = self.view.selected_text()
            if len(text) <= 80 and "\n" not in text:
                self.find_entry.set_text(text)
        self.find_entry.grab_focus()
        self.find_entry.select_region(0, -1)

    def close_find(self):
        self.find_bar.hide()
        self._search("")
        self.view.area.grab_focus()

    def _on_find_key(self, _w, ev):
        name = Gdk.keyval_name(ev.keyval)
        if name == "Escape":
            self.close_find()
        elif name in ("Return", "KP_Enter"):
            if self.find_entry.get_text() != self._query:
                self._search()  # typed just now
            else:
                self.step_match(-1 if ev.state & Gdk.ModifierType.SHIFT_MASK else 1)
        else:
            return False
        return True

    def _search(self, query=None):
        query = self.find_entry.get_text() if query is None else query
        if self._search_id:
            GLib.source_remove(self._search_id)
            self._search_id = 0
        self._query, self._found = query, []
        self.view.matches, self.view.current_match = {}, None
        self.view.area.queue_draw()
        if query.strip():
            self._search_id = GLib.idle_add(self._search_some, iter(range(self.view.page_count)), self.view.current)
        self._update_count()

    def _search_some(self, pages, start_page):
        """Searches for a few milliseconds at a time, so typing and scrolling go on during a long search."""
        until = GLib.get_monotonic_time() + 12_000
        while GLib.get_monotonic_time() < until:
            page = next(pages, None)
            if page is None:
                self._search_id = 0
                if self._found and self.view.current_match is None:
                    self.view.show_match(self._found[0])  # only before the page being read
                self._update_count()
                return False
            found = self.view.text(page).find_all(self._query)
            if found:
                self.view.matches[page] = found
                self._found += [(page, a, b) for a, b in found]
                if self.view.current_match is None and page >= start_page:
                    self.view.show_match((page, *found[0]))
                self.view.area.queue_draw()
        self._update_count()
        return True

    def step_match(self, step):
        if not self.find_bar.get_visible():
            return self.open_find()
        if self._found:
            current = self.view.current_match
            index = self._found.index(current) + step if current in self._found else 0
            self.view.show_match(self._found[index % len(self._found)])
            self._update_count()

    def _update_count(self):
        if not self._query.strip():
            text = ""
        elif self._found:
            current = self.view.current_match
            index = self._found.index(current) + 1 if current in self._found else 0
            text = f"{index} / {len(self._found)}"
        else:
            text = "…" if self._search_id else tr("find.none")
        self.find_count.set_text(text)

    # ---- keys -----------------------------------------------------------------------------------

    def handle_key(self, name, ctrl, shift):
        """Shortcuts of the open document. Returns True when the key was used."""
        v = self.view
        if name == "f3":
            self.step_match(-1 if shift else 1)
            return True
        if ctrl:
            action = {"f": self.open_find, "b": self.toggle_pane, "d": self.toggle_bookmark, "h": self.toggle_highlight,
                      "r": v.rotate, "p": self.print_document, "up": lambda: v.step_page(-1),
                      "down": lambda: v.step_page(1), "0": lambda: v.set_zoom(1), "kp_0": lambda: v.set_zoom(1),
                      "1": lambda: v.set_fit("width"), "kp_1": lambda: v.set_fit("width"),
                      "plus": lambda: v.zoom_by(1.2), "equal": lambda: v.zoom_by(1.2), "kp_add": lambda: v.zoom_by(1.2),
                      "minus": lambda: v.zoom_by(1 / 1.2), "kp_subtract": lambda: v.zoom_by(1 / 1.2)}.get(name)
            if action is None and not self._typing():
                action = {"c": self.copy, "a": v.select_all}.get(name)
        elif self._typing() or self._in_pane():
            return False
        else:
            action = {"home": lambda: v.goto_page(0), "end": self._go_end,
                      "page_down": lambda: v.scroll_screen(1), "page_up": lambda: v.scroll_screen(-1),
                      "space": lambda: v.scroll_screen(-1 if shift else 1),
                      "down": lambda: v.scroll_by(60), "up": lambda: v.scroll_by(-60),
                      "right": lambda: v.scroll_by(dx=60), "left": lambda: v.scroll_by(dx=-60),
                      "escape": self.close_find if self.find_bar.get_visible() else None}.get(name)
        if action is None:
            return False
        action()
        return True

    def _typing(self):
        return isinstance(self.window.get_focus(), Gtk.Entry)

    def _in_pane(self):
        """The contents and notes lists use the arrow keys themselves."""
        focus = self.window.get_focus()
        return focus is not None and focus.is_ancestor(self.pane)

    def _go_end(self):
        v = self.view
        v.goto_page(v.page_count - 1)
        if v.mode != core.SINGLE:
            v.scroll_by(v.layout.total)
