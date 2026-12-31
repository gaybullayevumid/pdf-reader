"""One open document: header buttons, find bar, side pane, page view and the bar with page, zoom and view controls."""

import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import core  # noqa: E402
from .i18n import tr  # noqa: E402
from .sidepane import SidePane  # noqa: E402
from .store import COVER_SIZE, cover_path  # noqa: E402
from .viewer import PdfView, render_page  # noqa: E402
from .widgets import Translated, add_action, label, menu_of, row_of  # noqa: E402

ZOOMS = (50, 75, 100, 125, 150, 200, 300, 400)
SAFE_LINKS = ("http://", "https://", "mailto:")


class DocumentView(Gtk.Box, Translated):
    """The window puts header_start, header_end and title_widget into its header bar while the tab is selected."""

    def __init__(self, window, doc, path, item, protected=False):
        Gtk.Box.__init__(self, orientation=Gtk.Orientation.VERTICAL)
        Translated.__init__(self)
        self.window, self.doc, self.path = window, doc, path
        self.settings, self.library, self.annotations = window.settings, window.library, window.annotations
        self._save_id = self._search_id = self._cover_id = 0
        self._query = ""
        self._found = []  # matches in document order
        self._under = None  # the highlight under the context menu

        self.view = PdfView(doc, lambda page: self.annotations.highlights(self.path, page))
        self.view.restore(item.get("page", 0), item.get("zoom"), item.get("fit", "width"),
                          item.get("mode", core.CONTINUOUS), item.get("rotation", 0))
        self._add_actions()
        self._build_header()
        self.pane = SidePane(self)
        self.split = Adw.OverlaySplitView(sidebar=self.pane, content=self.view.scroller, vexpand=True,
                                          min_sidebar_width=230, max_sidebar_width=300, enable_show_gesture=False,
                                          enable_hide_gesture=False)
        self.toasts = Adw.ToastOverlay(child=self.split)  # above the bottom bar, so no button is covered
        self.frame = Adw.ToolbarView(content=self.toasts, bottom_bar_style=Adw.ToolbarStyle.RAISED)
        self.frame.add_top_bar(self._build_find())
        self.frame.add_bottom_bar(self._build_bottom())
        self.append(self.frame)

        self.view.connect("changed", lambda *_: self.sync())
        self.view.connect("link-activated", self._on_link)
        self.view.connect("context-menu", self._on_context_menu)
        self.pane.stack.set_visible_child_name(
            self.settings["side_tab"] if self.settings["side_tab"] in SidePane.TABS else "pages")
        self.pane.stack.connect("notify::visible-child-name", self._on_side_tab)
        self.split.connect("notify::show-sidebar", self._on_sidebar)
        self.apply_settings()
        if not protected:  # the picture of a protected document is not left on the disk
            self._cover_id = GLib.idle_add(self._save_cover, priority=GLib.PRIORITY_LOW)

    # ---- UI -------------------------------------------------------------------------------------

    def _add_actions(self):
        v = self.view
        self.actions = Gio.SimpleActionGroup()
        boolean = GLib.Variant("b", False)

        def add(name, handler, **kw):
            return add_action(self.actions, name, handler, **kw)
        self.pane_action = add("pane", self.toggle_pane, state=boolean)
        self.favorite_action = add("favorite", self.toggle_favorite, state=boolean)
        self.bookmark_action = add("bookmark", self.toggle_bookmark, state=boolean)
        self.night_action = add("night", self.toggle_night, state=boolean)
        self.mode_action = add("mode", v.set_mode, state=GLib.Variant("s", v.mode), param=True)
        self.copy_action = add("copy", self.copy)
        self.highlight_action = add("highlight-selection", self.toggle_highlight)
        for name, handler in (("find", self.open_find), ("find-next", lambda: self.step_match(1)),
                              ("find-previous", lambda: self.step_match(-1)), ("find-close", self.close_find),
                              ("highlight", self.toggle_highlight), ("select-all", v.select_all),
                              ("remove-highlight", lambda: self.remove_highlight(self._under)),
                              ("rotate", v.rotate), ("print", self.print_document), ("folder", self.show_in_folder),
                              ("copy-path", self.copy_path), ("close", lambda: self.window.close_document(self)),
                              ("next", lambda: v.step_page(1)), ("previous", lambda: v.step_page(-1)),
                              ("zoom-in", lambda: v.zoom_by(1.2)), ("zoom-out", lambda: v.zoom_by(1 / 1.2))):
            add(name, handler)
        add("zoom", lambda z: v.set_fit(z) if z in ("width", "page") else v.set_zoom(int(z) / 100), param=True)
        self.insert_action_group("view", self.actions)

    def _build_header(self):
        self.title_widget = Adw.WindowTitle(title=os.path.basename(self.path))
        self.favorite_btn = self.icon_button("non-starred-symbolic", "viewer.favorite", "view.favorite", toggle=True)
        self.bookmark_btn = self.icon_button("user-bookmarks-symbolic", "viewer.bookmark.tip", "view.bookmark", toggle=True)
        self.header_start = row_of(
            self.icon_button("sidebar-show-symbolic", "viewer.sidePane.tip", "view.pane", toggle=True),
            self.icon_button("document-open-symbolic", "toolbar.open.tip", "win.open"), self.favorite_btn, spacing=4)
        menu = Gtk.MenuButton(icon_name="open-menu-symbolic", primary=True)
        menu.add_css_class("flat")
        self._fill_menu = lambda: menu.set_menu_model(menu_of(
            [(tr("viewer.print"), "view.print", None), (tr("viewer.rotate"), "view.rotate", None)],
            [(tr("viewer.openLocation"), "view.folder", None), (tr("viewer.copyPath"), "view.copy-path", None)],
            [(tr("toolbar.fullscreen"), "win.fullscreen", None), (tr("nav.settings"), "win.settings", None)],
            [(tr("viewer.closeDocument"), "view.close", None)]))
        self._fill_menu()
        self.header_end = row_of(
            self.icon_button("edit-find-symbolic", "viewer.find.tip", "view.find"),
            self.icon_button("document-edit-symbolic", "viewer.highlight.tip", "view.highlight"),
            self.bookmark_btn, menu, spacing=4)
        for box in (self.header_start, self.header_end):  # they live outside this widget
            box.insert_action_group("view", self.actions)

    def _build_find(self):
        self.find_entry = Gtk.SearchEntry(width_chars=28, hexpand=True)
        self.t(self.find_entry.set_placeholder_text, "find.placeholder")
        self.find_entry.connect("search-changed", self._on_find_text)
        self.find_entry.connect("stop-search", lambda *_: self.close_find())
        self.find_count = label("", "dim-label", "numeric", width_chars=10, xalign=0.5)
        self.find_bar = Gtk.SearchBar(child=row_of(
            self.find_entry, self.find_count,
            self.icon_button("go-up-symbolic", "find.previous", "view.find-previous"),
            self.icon_button("go-down-symbolic", "find.next", "view.find-next"),
            self.icon_button("window-close-symbolic", "find.close", "view.find-close"), spacing=6))
        return self.find_bar

    def _build_bottom(self):
        self.page_entry = Gtk.Entry(max_width_chars=5, width_chars=4, xalign=1.0, input_purpose=Gtk.InputPurpose.DIGITS)
        self.page_entry.connect("activate", self._on_page_entry)
        focus = Gtk.EventControllerFocus()
        focus.connect("leave", lambda *_: self.sync())
        self.page_entry.add_controller(focus)
        self.t(self.page_entry.set_tooltip_text, "viewer.gotoPage")
        self.page_total = label("", "numeric", margin_start=2, margin_end=4)
        pages = row_of(self.icon_button("go-up-symbolic", "viewer.previous.tip", "view.previous"),
                       self.icon_button("go-down-symbolic", "viewer.next.tip", "view.next"),
                       self.page_entry, self.page_total, spacing=4)

        self.zoom_btn = Gtk.MenuButton(direction=Gtk.ArrowType.UP)
        self.zoom_btn.add_css_class("flat")
        self.zoom_label = label("", "numeric", width_chars=5, xalign=0.5)
        self.zoom_btn.set_child(self.zoom_label)
        self.t(self.zoom_btn.set_tooltip_text, "viewer.zoom")
        self._fill_zoom = lambda: self.zoom_btn.set_menu_model(menu_of(
            [(tr("viewer.fitWidth"), "view.zoom", "width"), (tr("viewer.fitPage"), "view.zoom", "page")],
            [(f"{z}%", "view.zoom", str(z)) for z in ZOOMS]))
        self._fill_zoom()
        zoom = row_of(self.icon_button("zoom-out-symbolic", "viewer.zoomOut", "view.zoom-out"), self.zoom_btn,
                      self.icon_button("zoom-in-symbolic", "viewer.zoomIn", "view.zoom-in"), spacing=4)

        icons = {core.SINGLE: "view-paged-symbolic", core.CONTINUOUS: "view-continuous-symbolic",
                 core.TWO: "view-dual-symbolic"}
        modes = row_of(*(self.icon_button((icons[m], "x-office-document-symbolic"), f"status.{m}", "view.mode", m, toggle=True)
                         for m in core.MODES),
                       self.icon_button("weather-clear-night-symbolic", "status.night.tip", "view.night", toggle=True),
                       spacing=4)
        return Gtk.CenterBox(start_widget=pages, center_widget=zoom, end_widget=modes, css_classes=["toolbar"])

    def retranslate(self):
        self.retranslate_texts()
        self._fill_menu()
        self._fill_zoom()
        self.pane.retranslate()
        self.sync()
        self._update_count()

    # ---- state ----------------------------------------------------------------------------------

    def sync(self):
        """Brings every control in line with the view and schedules saving the reading position."""
        v = self.view
        page, total = v.current + 1, v.page_count
        self.page_entry.set_text(str(page))
        self.page_total.set_text(f"/ {total}")
        self.zoom_label.set_text(f"{round(v.zoom * 100)}%")
        self.title_widget.set_subtitle(tr("doc.progress", page, total, page * 100 // total))
        self.mode_action.set_state(GLib.Variant("s", v.mode))
        self.night_action.set_state(GLib.Variant("b", bool(self.settings["night"])))
        self.pane_action.set_state(GLib.Variant("b", self.split.get_show_sidebar()))
        favorite = bool((self.library.get(self.path) or {}).get("favorite"))
        self.favorite_action.set_state(GLib.Variant("b", favorite))
        self.favorite_btn.set_icon_name("starred-symbolic" if favorite else "non-starred-symbolic")
        self.favorite_btn.set_tooltip_text(tr("viewer.unfavorite" if favorite else "viewer.favorite"))
        marked = v.current in self.annotations.bookmarks(self.path)
        self.bookmark_action.set_state(GLib.Variant("b", marked))
        self.bookmark_btn.set_tooltip_text(tr("viewer.removeBookmark.tip" if marked else "viewer.bookmark.tip"))
        self.pane.thumbs.update(v.current, v.rotation, v.night)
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
        self._cover_id = 0
        target = cover_path(self.path)
        try:
            if os.path.exists(target) and os.path.getmtime(target) >= os.path.getmtime(self.path):
                return False
            page = self.doc.get_page(0)
            w, h = page.get_size()
            k = COVER_SIZE / max(w, h)
            os.makedirs(os.path.dirname(target), mode=0o700, exist_ok=True)
            render_page(page, w * k, h * k).write_to_png(target)
        except Exception:  # only decoration
            pass
        return False

    def close(self):
        """Stops all pending work; the tab is about to go away."""
        for name in ("_save_id", "_search_id", "_cover_id"):
            if getattr(self, name):
                GLib.source_remove(getattr(self, name))
                setattr(self, name, 0)
        self.save()
        self.pane.close()
        self.view.close()

    def apply_settings(self):
        """Applies what all documents share: night mode, theme, side pane and full screen."""
        full, narrow = self.window.is_fullscreen(), self.window.narrow
        self.view.set_colors(self.settings["night"], self.window.is_dark())
        self.split.set_collapsed(narrow)
        self.split.set_show_sidebar(bool(self.settings["side_pane"]) and not full and not narrow)
        self.frame.set_reveal_bottom_bars(not full)
        self.sync()

    def show_hint(self, key):
        self.window.toast(tr(key))

    # ---- commands -------------------------------------------------------------------------------

    def toggle_pane(self):
        show = not self.split.get_show_sidebar()
        if self.window.narrow or self.window.is_fullscreen():
            self.split.set_show_sidebar(show)  # laid over the pages for a moment, so not remembered
        else:
            self.settings["side_pane"] = show
            self.window.apply_settings()

    def _on_sidebar(self, *_):
        self.pane_action.set_state(GLib.Variant("b", self.split.get_show_sidebar()))

    def _on_side_tab(self, stack, _param):
        self.settings["side_tab"] = stack.get_visible_child_name() or "pages"

    def toggle_night(self):
        self.settings["night"] = not self.settings["night"]
        self.window.apply_settings()

    def _on_page_entry(self, entry):
        try:
            self.view.goto_page(int(entry.get_text()) - 1)
        except ValueError:
            pass
        self.sync()
        self.view.grab_focus()

    def toggle_favorite(self):
        self.library.toggle_favorite(self.path)
        self.sync()

    def toggle_bookmark(self, page=None):
        added = self.annotations.toggle_bookmark(self.path, self.view.current if page is None else page)
        if added:
            self.show_hint("viewer.bookmarkAdded")
        self.pane.refresh_notes()
        self.sync()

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
        self.view.queue_draw()

    def show_highlight(self, mark):
        current = self.view.current_match
        self.view.show_match((mark["page"], mark["start"], mark["end"]))
        self.view.current_match = current

    def copy(self):
        text = self.view.selected_text()
        if text:
            self._to_clipboard(text)

    def _to_clipboard(self, text):
        self.get_clipboard().set_content(Gdk.ContentProvider.new_for_value(text))

    def copy_path(self):
        self._to_clipboard(self.path)
        self.show_hint("viewer.pathCopied")

    def _finish_launch(self, finish, result):
        try:
            finish(result)
        except GLib.Error as e:
            if not e.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                self.window.toast(e.message)

    def show_in_folder(self):
        launcher = Gtk.FileLauncher.new(Gio.File.new_for_path(self.path))
        launcher.open_containing_folder(self.window, None,
                                        lambda _l, r: self._finish_launch(launcher.open_containing_folder_finish, r))

    def _on_link(self, _v, uri):
        if uri and uri.lower().startswith(SAFE_LINKS):  # a document must not start other programs
            launcher = Gtk.UriLauncher.new(uri)
            launcher.launch(self.window, None, lambda _l, r: self._finish_launch(launcher.launch_finish, r))

    def _on_context_menu(self, view, x, y, page, caret):
        selected = view.has_selection
        removes = selected and self.selection_highlighted()
        self.copy_action.set_enabled(selected)
        self.highlight_action.set_enabled(selected)
        self._under = next((h for h in self.annotations.highlights(self.path, page) if h["start"] <= caret <= h["end"]), None)
        items = [(tr("viewer.copy"), "view.copy", None), (tr("viewer.selectAll"), "view.select-all", None),
                 (tr("viewer.removeHighlight" if removes else "viewer.highlight"), "view.highlight-selection", None)]
        if self._under and not removes:
            items.append((tr("viewer.removeHighlight"), "view.remove-highlight", None))
        menu = Gtk.PopoverMenu(menu_model=menu_of(items), has_arrow=False, halign=Gtk.Align.START)
        menu.set_parent(self.frame)
        point = view.translate_coordinates(self.frame, x, y) or (x, y)
        at = Gdk.Rectangle()
        at.x, at.y, at.width, at.height = int(point[0]), int(point[1]), 1, 1
        menu.set_pointing_to(at)
        # the action runs after the menu has closed, so it must keep its parent until then
        menu.connect("closed", lambda m: GLib.idle_add(lambda: m.unparent()))
        menu.popup()

    # ---- printing -------------------------------------------------------------------------------

    def print_operation(self):
        op = Gtk.PrintOperation(n_pages=self.view.page_count, current_page=self.view.current, unit=Gtk.Unit.POINTS,
                                use_full_page=True, allow_async=True, job_name=os.path.basename(self.path), embed_page_setup=True)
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
            self.window.toast(tr("viewer.print.failed"))

    # ---- find -----------------------------------------------------------------------------------

    def open_find(self):
        self.find_bar.set_search_mode(True)
        picked = self.view.selection()
        if len(picked) == 1:
            text = self.view.selected_text()
            if len(text) <= 80 and "\n" not in text:
                self.find_entry.set_text(text)
        self.find_entry.grab_focus()
        self.find_entry.select_region(0, -1)

    def close_find(self):
        self.find_bar.set_search_mode(False)
        self._search("")
        self.view.grab_focus()

    def _on_find_text(self, *_):
        if self.find_bar.get_search_mode() and self.find_entry.get_text() != self._query:
            self._search()

    def _find_enter(self, step):
        if self.find_entry.get_text() != self._query:
            self._search()  # typed just now
        else:
            self.step_match(step)

    def _search(self, query=None):
        query = self.find_entry.get_text() if query is None else query
        if self._search_id:
            GLib.source_remove(self._search_id)
            self._search_id = 0
        self._query, self._found = query, []
        self.view.matches, self.view.current_match = {}, None
        self.view.queue_draw()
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
            found = self.view.find_on(page, self._query)
            if found:
                self.view.matches[page] = found
                self._found += [(page, a, b) for a, b in found]
                if self.view.current_match is None and page >= start_page:
                    self.view.show_match((page, *found[0]))
                self.view.queue_draw()
        self._update_count()
        return True

    def step_match(self, step):
        if not self.find_bar.get_search_mode():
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
        if name == "escape" and self.find_bar.get_search_mode():
            self.close_find()
            return True
        if name in ("return", "kp_enter") and self._focus_in(self.find_entry):
            self._find_enter(-1 if shift else 1)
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
        elif self._typing() or self._focus_in(self.pane):
            return False
        else:
            action = {"home": lambda: v.goto_page(0), "end": self._go_end,
                      "page_down": lambda: v.scroll_screen(1), "page_up": lambda: v.scroll_screen(-1),
                      "space": lambda: v.scroll_screen(-1 if shift else 1),
                      "down": lambda: v.scroll_by(60), "up": lambda: v.scroll_by(-60),
                      "right": lambda: v.scroll_by(dx=60), "left": lambda: v.scroll_by(dx=-60)}.get(name)
        if action is None:
            return False
        action()
        return True

    def _typing(self):
        return isinstance(self.window.get_focus(), Gtk.Text)

    def _focus_in(self, widget):
        focus = self.window.get_focus()
        return focus is not None and (focus is widget or focus.is_ancestor(widget))

    def _go_end(self):
        v = self.view
        v.goto_page(v.page_count - 1)
        if v.mode != core.SINGLE:
            v.scroll_by(v.layout.total)
