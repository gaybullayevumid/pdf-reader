"""Main window and application."""

import os
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Poppler", "0.18")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Poppler  # noqa: E402

from . import APP_ID, APP_NAME, i18n  # noqa: E402
from .document import DocumentView  # noqa: E402
from .i18n import tr  # noqa: E402
from .library import LibraryView, SettingsDialog  # noqa: E402
from .store import Annotations, Library, Settings  # noqa: E402
from .widgets import Translated, add_action, shortcut  # noqa: E402

CSS = """
.cover { border-radius: 4px; box-shadow: 0 1px 4px rgba(0, 0, 0, 0.35); margin: 4px; }
.padded { padding: 16px; }
.tile { padding: 10px; border-radius: 12px; }
.tile:hover { background-color: alpha(currentColor, 0.07); }
"""
NARROW = 760


class MainWindow(Adw.ApplicationWindow, Translated):
    def __init__(self, app, settings):
        Adw.ApplicationWindow.__init__(self, application=app, title=APP_NAME, icon_name="pdf-reader")
        Translated.__init__(self)
        self.settings = settings
        self.annotations = Annotations()
        self.library = Library(self.annotations)
        self.narrow = False
        self._save_id = 0
        self._page = None  # the tab whose controls are in the header bar

        window = settings["window"]
        self.set_default_size(window["width"], window["height"])
        self.set_size_request(560, 420)
        add_action(self, "open", self.choose_file)
        add_action(self, "fullscreen", self.toggle_fullscreen)
        add_action(self, "settings", self.show_settings)
        self._build()
        self.apply_settings()
        Adw.StyleManager.get_default().connect("notify::dark", lambda *_: self.apply_settings())

        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        drop.connect("drop", self._on_drop)
        self.add_controller(drop)
        narrow = Adw.Breakpoint.new(Adw.BreakpointCondition.parse(f"max-width: {NARROW}px"))
        narrow.connect("apply", lambda *_: self._set_narrow(True))
        narrow.connect("unapply", lambda *_: self._set_narrow(False))
        self.add_breakpoint(narrow)

        self.connect("notify::fullscreened", self._on_fullscreen)
        for name in ("default-width", "default-height", "maximized"):
            self.connect(f"notify::{name}", self._schedule_save)
        self.connect("close-request", self._on_close)
        if settings["remember_window"]:
            if window.get("maximized"):
                self.maximize()
            if window.get("fullscreen"):
                self.fullscreen()

    def _build(self):
        self.header = Adw.HeaderBar()
        self.tabs = Adw.TabView(vexpand=True)
        self.tab_bar = Adw.TabBar(view=self.tabs, autohide=False)
        self.home = LibraryView(self)
        page = self.tabs.append_pinned(self.home)
        page.set_icon(Gio.ThemedIcon.new("go-home-symbolic"))
        self.t(page.set_title, "nav.home")
        self.t(page.set_tooltip, "tabs.home.tip")
        self.tabs.connect("notify::selected-page", self._on_switch)
        self.tabs.connect("close-page", self._on_close_page)
        self.toasts = Adw.ToastOverlay(child=self.tabs)
        self.frame = Adw.ToolbarView(content=self.toasts)
        self.frame.add_top_bar(self.header)
        self.frame.add_top_bar(self.tab_bar)
        self.set_content(self.frame)
        self._on_switch()

    # ---- tabs -----------------------------------------------------------------------------------

    @property
    def documents(self):
        pages = (self.tabs.get_nth_page(i).get_child() for i in range(self.tabs.get_n_pages()))
        return [p for p in pages if isinstance(p, DocumentView)]

    @property
    def document(self):
        return self._page if isinstance(self._page, DocumentView) else None

    def select(self, view):
        self.tabs.set_selected_page(self.tabs.get_page(view))

    def _add_tab(self, view):
        page = self.tabs.append(view)
        page.set_title(os.path.basename(view.path))
        page.set_tooltip(GLib.markup_escape_text(view.path))
        self.select(view)

    def _on_switch(self, *_):
        selected = self.tabs.get_selected_page()
        page = selected.get_child() if selected else self.home
        if page is not self._page:
            if self._page:
                self.header.remove(self._page.header_start)
                self.header.remove(self._page.header_end)
            self._page = page
            self.header.pack_start(page.header_start)
            self.header.pack_end(page.header_end)
            self.header.set_title_widget(page.title_widget)
        if page is self.home:
            for view in self.documents:
                view.save()
            self.home.refresh()
            self.set_title(APP_NAME)
        else:
            page.view.grab_focus()
            self.set_title(f"{os.path.basename(page.path)} - {APP_NAME}")
        self._update_bars()

    def _update_bars(self):
        """Full screen shows only the pages of a document; the tab bar appears with the first document."""
        self.frame.set_reveal_top_bars(not (self.is_fullscreen() and self.document))
        self.tab_bar.set_visible(self.tabs.get_n_pages() > 1)

    def _on_close_page(self, tabs, page):
        view = page.get_child()
        if view is not self.home:
            view.close()
        tabs.close_page_finish(page, view is not self.home)
        self._update_bars()
        self.home.refresh()
        return True

    def close_document(self, view):
        self.tabs.close_page(self.tabs.get_page(view))

    def _step_tab(self, step):
        index = self.tabs.get_page_position(self.tabs.get_selected_page()) + step
        self.tabs.set_selected_page(self.tabs.get_nth_page(index % self.tabs.get_n_pages()))

    def library_changed(self):
        self.home.refresh()
        for view in self.documents:
            view.sync()

    # ---- opening --------------------------------------------------------------------------------

    def choose_file(self):
        pdf = Gtk.FileFilter(name="PDF")
        pdf.add_mime_type("application/pdf")
        pdf.add_suffix("pdf")
        filters = Gio.ListStore(item_type=Gtk.FileFilter)
        filters.append(pdf)
        dialog = Gtk.FileDialog(title=tr("toolbar.open"), filters=filters, default_filter=pdf)
        dialog.open_multiple(self, None, self._on_chosen)

    def _on_chosen(self, dialog, result):
        try:
            files = dialog.open_multiple_finish(result)
        except GLib.Error as e:
            if not e.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                self.toast(tr("opener.pickerFailed"))
            return
        for file in files:
            if file.get_path():
                self.open_path(file.get_path())

    def open_path(self, path, password=None):
        path = os.path.realpath(path)
        view = next((d for d in self.documents if d.path == path), None)
        if view:
            self.select(view)
            return
        if not os.path.isfile(path) or not os.access(path, os.R_OK):
            self.toast(tr("viewer.error.access"))
            return
        try:
            doc = Poppler.Document.new_from_file(GLib.filename_to_uri(path, None), password)
        except GLib.Error as e:
            if e.matches(Poppler.error_quark(), Poppler.Error.ENCRYPTED):
                self.ask_password(os.path.basename(path), password is not None, lambda p: self.open_path(path, p))
            else:
                self.toast(tr("viewer.error.invalid"))
            return
        if doc.get_n_pages() < 1:
            self.toast(tr("viewer.error.invalid"))
            return
        item = self.library.touch(path, os.path.getsize(path))
        self._add_tab(DocumentView(self, doc, path, item, protected=password is not None))

    def ask_password(self, name, retry, then):
        dialog = Adw.AlertDialog(heading=tr("pw.retryTitle" if retry else "pw.title"), body=name)
        entry = Gtk.PasswordEntry(show_peek_icon=True, activates_default=True, placeholder_text=tr("pw.placeholder"))
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", tr("pw.cancel"))
        dialog.add_response("open", tr("pw.open"))
        dialog.set_response_appearance("open", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("open")
        dialog.set_close_response("cancel")
        dialog.set_focus(entry)
        dialog.connect("response", lambda _d, answer: then(entry.get_text()) if answer == "open" else None)
        dialog.present(self)

    def toast(self, text):
        (self.document or self).toasts.add_toast(Adw.Toast(title=text, use_markup=False, timeout=4))

    def _on_drop(self, _target, files, _x, _y):
        paths = [f.get_path() for f in files.get_files() if f.get_path()]
        pdfs = [p for p in paths if p.lower().endswith(".pdf")]
        for path in pdfs:
            self.open_path(path)
        if paths and not pdfs:
            self.toast(tr("opener.onlyPdf"))
        return bool(pdfs)

    # ---- keys -----------------------------------------------------------------------------------

    def _on_key(self, _c, keyval, keycode, state):
        focus = self.get_focus()
        if self.get_visible_dialog() or (focus and focus.get_ancestor(Gtk.Popover)):
            return False  # dialogs and menus use the keys themselves
        return self.handle_key(*shortcut(self.get_display(), keyval, keycode, state))

    def handle_key(self, name, ctrl, shift):
        doc = self.document
        finding = doc and doc.find_bar.get_search_mode()
        if name == "f11" or (name == "escape" and self.is_fullscreen() and not finding):
            self.toggle_fullscreen()
        elif ctrl and name == "o":
            self.choose_file()
        elif ctrl and name == "comma":
            self.show_settings()
        elif ctrl and name == "k":
            self.select(self.home)
            self.home.focus_search()
        elif ctrl and name == "w":
            if doc:
                self.close_document(doc)
        elif ctrl and name in ("tab", "iso_left_tab"):
            self._step_tab(-1 if shift else 1)
        elif name == "space" and isinstance(self.get_focus(), (Gtk.Button, Gtk.MenuButton)):
            return False
        else:
            return doc.handle_key(name, ctrl, shift) if doc else False
        return True

    # ---- window state ---------------------------------------------------------------------------

    def toggle_fullscreen(self):
        self.unfullscreen() if self.is_fullscreen() else self.fullscreen()

    def _on_fullscreen(self, *_):
        self._update_bars()
        for view in self.documents:
            view.apply_settings()
        self._schedule_save()

    def _set_narrow(self, narrow):
        self.narrow = narrow
        self.home.apply_settings()
        for view in self.documents:
            view.apply_settings()

    def _schedule_save(self, *_):
        if self._save_id:
            GLib.source_remove(self._save_id)
        self._save_id = GLib.timeout_add(400, self._save_window)

    def _save_window(self):
        self._save_id = 0
        if self.settings["remember_window"]:
            # the default size follows the user's resizing and leaves out the maximized and full screen sizes
            width, height = self.get_default_size()
            state = {"width": width, "height": height, "maximized": self.is_maximized(),
                     "fullscreen": self.is_fullscreen()}
            if state != self.settings["window"]:
                self.settings["window"] = state
        return False

    def reset_window(self):
        self.unfullscreen()
        self.unmaximize()
        self.set_default_size(Settings.DEFAULTS["window"]["width"], Settings.DEFAULTS["window"]["height"])

    def _on_close(self, *_):
        for view in self.documents:
            view.close()
        if self._save_id:
            GLib.source_remove(self._save_id)
        self._save_window()
        return False

    # ---- settings -------------------------------------------------------------------------------

    def is_dark(self):
        return Adw.StyleManager.get_default().get_dark()

    def apply_settings(self):
        scheme = {"dark": Adw.ColorScheme.FORCE_DARK, "light": Adw.ColorScheme.FORCE_LIGHT}
        Adw.StyleManager.get_default().set_color_scheme(scheme.get(self.settings["theme"], Adw.ColorScheme.DEFAULT))
        for view in self.documents:
            view.apply_settings()

    def show_settings(self):
        SettingsDialog(self).present(self)

    def set_language(self, code):
        self.settings["language"] = code
        i18n.set_language(code)
        self.retranslate_texts()
        self.home.retranslate()
        for view in self.documents:
            view.retranslate()


class Application(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.window = None

    def _window(self):
        if self.window is None:
            settings = Settings()
            i18n.set_language(settings["language"] or i18n.system_language())
            css = Gtk.CssProvider()
            css.load_from_string(CSS)
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                      Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            self.window = MainWindow(self, settings)
        return self.window

    def do_activate(self):
        self._window().present()

    def do_open(self, files, _n, _hint):
        win = self._window()
        win.present()
        for f in files:
            if f.get_path():
                win.open_path(f.get_path())


def main(argv=None):
    GLib.set_prgname("pdf-reader")
    GLib.set_application_name(APP_NAME)
    return Application().run(argv if argv is not None else sys.argv)
