"""Main window and application."""

import os
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Poppler", "0.18")
from gi.repository import Gdk, Gio, GLib, Gtk, Poppler  # noqa: E402

from . import APP_ID, APP_NAME, i18n  # noqa: E402
from .document import DocumentView  # noqa: E402
from .i18n import tr  # noqa: E402
from .library import LibraryView  # noqa: E402
from .store import Annotations, Library, Settings  # noqa: E402
from .widgets import ELLIPSIZE_END, Translated, image, label, shortcut  # noqa: E402

CSS = b"""
.page-title { font-size: 20pt; font-weight: 700; }
.section { font-size: 12pt; font-weight: 600; }
.doc-name { font-weight: 600; }
.dim { opacity: 0.7; }
.card { padding: 14px; border-radius: 8px; border: 1px solid alpha(currentColor, 0.15);
        background-color: alpha(currentColor, 0.04); }
.rows, .nav { background-color: transparent; }
.drop { padding: 18px; border: 2px dashed alpha(currentColor, 0.3); background: none; box-shadow: none; }
.marked { color: #3584e4; }
.hint { padding: 10px 16px; border-radius: 8px; background-color: rgba(30, 30, 30, 0.92); color: white; }
"""


class MainWindow(Gtk.ApplicationWindow, Translated):
    def __init__(self, app, settings):
        Gtk.ApplicationWindow.__init__(self, application=app, title=APP_NAME)
        Translated.__init__(self)
        self.settings = settings
        self.annotations = Annotations()
        self.library = Library(self.annotations)
        self.is_full = self._max = False
        self._save_id = 0
        self._normal = (settings["window"]["width"], settings["window"]["height"])
        self._interface = self._desktop_settings()
        self._system_theme = Gtk.Settings.get_default().get_property("gtk-theme-name") or "Adwaita"

        self.set_default_size(*self._normal)
        self.set_size_request(720, 460)
        self.set_icon_name("pdf-reader")
        self._build()
        self._apply_theme()

        self.connect("key-press-event", self._on_key)
        self.connect("configure-event", self._on_configure)
        self.connect("window-state-event", self._on_state)
        self.connect("delete-event", self._on_close)
        self.drag_dest_set(Gtk.DestDefaults.ALL, [], Gdk.DragAction.COPY)
        self.drag_dest_add_uri_targets()
        self.connect("drag-data-received", self._on_drop)

        if settings["remember_window"]:
            if settings["window"].get("maximized"):
                self.maximize()
            if settings["window"].get("fullscreen"):
                self.fullscreen()

    def _build(self):
        header = Gtk.HeaderBar(show_close_button=True)
        self.title_label = label(css="doc-name", ellipsize=ELLIPSIZE_END, xalign=0.5)
        header.set_custom_title(self.title_label)
        header.pack_start(self.icon_button("document-open-symbolic", "toolbar.open.tip", self.choose_file))
        header.pack_end(self.icon_button("view-fullscreen-symbolic", "toolbar.fullscreen.tip", self.toggle_fullscreen))
        self.set_titlebar(header)

        self.tabs = Gtk.Notebook(scrollable=True, show_border=False)
        self.home = LibraryView(self)
        home_tab = Gtk.Box(spacing=6)
        home_tab.pack_start(image("go-home-symbolic"), False, False, 0)
        home_label = label()
        self.t(home_label.set_text, "nav.home")
        self.t(home_tab.set_tooltip_text, "tabs.home.tip")
        home_tab.pack_start(home_label, False, False, 0)
        home_tab.show_all()
        self.tabs.append_page(self.home, home_tab)
        self.tabs.connect("switch-page", self._on_switch)
        self.tabs.connect("page-reordered", self._on_reordered)
        self.add(self.tabs)
        header.show_all()
        self.tabs.show_all()
        self._update_title(self.home)

    # ---- tabs -----------------------------------------------------------------------------------

    @property
    def documents(self):
        return [p for p in self.tabs.get_children() if isinstance(p, DocumentView)]

    @property
    def document(self):
        page = self.tabs.get_nth_page(self.tabs.get_current_page())
        return page if isinstance(page, DocumentView) else None

    def _add_tab(self, view):
        tab = Gtk.Box(spacing=6)
        tab.pack_start(label(os.path.basename(view.path), ellipsize=ELLIPSIZE_END, width_chars=14, max_width_chars=24),
                       True, True, 0)
        close = Gtk.Button(relief=Gtk.ReliefStyle.NONE, focus_on_click=False)
        close.set_image(image("window-close-symbolic"))
        view.t(close.set_tooltip_text, "viewer.closeDocument")
        close.connect("clicked", lambda *_: self.close_document(view))
        tab.pack_start(close, False, False, 0)
        tab.set_tooltip_text(view.path)
        tab.show_all()
        self.tabs.append_page(view, tab)
        self.tabs.set_tab_reorderable(view, True)
        self.tabs.set_current_page(self.tabs.page_num(view))

    def _on_switch(self, _tabs, page, _index):
        if page is self.home:
            for view in self.documents:
                view.save()
            self.home.refresh()
        else:
            GLib.idle_add(lambda: page.view.area.grab_focus() if page.get_parent() else None)
        self._update_title(page)
        self._apply_fullscreen(page)

    def _on_reordered(self, tabs, _page, _index):
        if tabs.page_num(self.home) != 0:  # Home stays first
            tabs.reorder_child(self.home, 0)

    def close_document(self, view):
        view.save()
        view.destroy()
        self.home.refresh()

    def _step_tab(self, step):
        self.tabs.set_current_page((self.tabs.get_current_page() + step) % self.tabs.get_n_pages())

    def library_changed(self):
        self.home.refresh()
        for view in self.documents:
            view._sync()

    def _update_title(self, page):
        name = os.path.basename(page.path) if isinstance(page, DocumentView) else None
        self.title_label.set_text(name or APP_NAME)
        self.set_title(f"{name} - {APP_NAME}" if name else APP_NAME)

    # ---- opening --------------------------------------------------------------------------------

    def choose_file(self):
        dlg = Gtk.FileChooserNative.new(tr("toolbar.open"), self, Gtk.FileChooserAction.OPEN, None, None)
        dlg.set_select_multiple(True)
        flt = Gtk.FileFilter()
        flt.set_name("PDF")
        flt.add_mime_type("application/pdf")
        flt.add_pattern("*.pdf")
        flt.add_pattern("*.PDF")
        dlg.add_filter(flt)
        paths = dlg.get_filenames() if dlg.run() == Gtk.ResponseType.ACCEPT else []
        dlg.destroy()
        for path in paths:
            self.open_path(path)

    def open_path(self, path):
        path = os.path.realpath(path)
        view = next((d for d in self.documents if d.path == path), None)
        if view:
            self.tabs.set_current_page(self.tabs.page_num(view))
            return
        if not os.path.isfile(path) or not os.access(path, os.R_OK):
            self.message(tr("viewer.error.access"))
            return
        password = None
        while True:
            try:
                doc = Poppler.Document.new_from_file(GLib.filename_to_uri(path, None), password)
                break
            except GLib.Error as e:
                if not e.matches(Poppler.error_quark(), Poppler.Error.ENCRYPTED):
                    self.message(tr("viewer.error.invalid"))
                    return
                password = self._ask_password(os.path.basename(path), retry=password is not None)
                if password is None:
                    return
        if doc.get_n_pages() < 1:
            self.message(tr("viewer.error.invalid"))
            return
        item = self.library.touch(path, os.path.getsize(path))
        self._add_tab(DocumentView(self, doc, path, item, protected=password is not None))

    def _ask_password(self, name, retry):
        dlg = Gtk.Dialog(title=tr("pw.retryTitle" if retry else "pw.title"), transient_for=self, modal=True)
        area = dlg.get_content_area()
        area.add(label(name, "doc-name", margin=12, ellipsize=ELLIPSIZE_END, max_width_chars=40))
        entry = Gtk.Entry(visibility=False, input_purpose=Gtk.InputPurpose.PASSWORD, activates_default=True,
                          placeholder_text=tr("pw.placeholder"), margin=12, margin_top=0)
        area.add(entry)
        dlg.add_button(tr("pw.cancel"), Gtk.ResponseType.CANCEL)
        dlg.add_button(tr("pw.open"), Gtk.ResponseType.OK).get_style_context().add_class("suggested-action")
        dlg.set_default_response(Gtk.ResponseType.OK)
        dlg.show_all()
        entry.grab_focus()
        result = entry.get_text() if dlg.run() == Gtk.ResponseType.OK else None
        dlg.destroy()
        return result

    def message(self, text):
        dlg = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.ERROR,
                                buttons=Gtk.ButtonsType.CLOSE, text=text)
        dlg.run()
        dlg.destroy()

    def _on_drop(self, _w, _ctx, _x, _y, data, _info, _time):
        paths = [Gio.File.new_for_uri(uri).get_path() for uri in data.get_uris()]
        pdfs = [p for p in paths if p and p.lower().endswith(".pdf")]
        # after the drop has finished: opening may show a dialog
        if pdfs:
            GLib.idle_add(lambda: [self.open_path(p) for p in pdfs] and False)
        elif paths:
            GLib.idle_add(lambda: self.message(tr("opener.onlyPdf")))

    # ---- keys -----------------------------------------------------------------------------------

    def _on_key(self, _w, ev):
        name, ctrl, shift = shortcut(ev)
        doc = self.document
        if name == "f11" or (name == "escape" and self.is_full and not (doc and doc.find_bar.get_visible())):
            self.toggle_fullscreen()
        elif ctrl and name == "o":
            self.choose_file()
        elif ctrl and name == "k":
            self.tabs.set_current_page(0)
            self.home.focus_search()
        elif ctrl and name == "w":
            if doc:
                self.close_document(doc)
        elif ctrl and name in ("tab", "iso_left_tab"):
            self._step_tab(-1 if shift else 1)
        elif name == "space" and isinstance(self.get_focus(), Gtk.Button):
            return False
        else:
            return doc.handle_key(name, ctrl, shift) if doc else False
        return True

    # ---- window state ---------------------------------------------------------------------------

    def toggle_fullscreen(self):
        self.unfullscreen() if self.is_full else self.fullscreen()

    def _apply_fullscreen(self, page):
        """Full screen shows only the pages of a document."""
        self.tabs.set_show_tabs(not (self.is_full and isinstance(page, DocumentView)))

    def _on_state(self, _w, ev):
        self._max = bool(ev.new_window_state & Gdk.WindowState.MAXIMIZED)
        full = bool(ev.new_window_state & Gdk.WindowState.FULLSCREEN)
        if full != self.is_full:
            self.is_full = full
            self._apply_fullscreen(self.document)
            for view in self.documents:
                view.apply_settings()
            if self.home.kind == "settings":
                GLib.idle_add(self.home.refresh)
        self._schedule_save()

    def _on_configure(self, *_):
        self._schedule_save()
        return False

    def _schedule_save(self):
        if self._save_id:
            GLib.source_remove(self._save_id)
        self._save_id = GLib.timeout_add(400, self._save_window)

    def _save_window(self):
        self._save_id = 0
        if not (self._max or self.is_full):
            self._normal = tuple(self.get_size())
        if self.settings["remember_window"]:
            w, h = self._normal
            state = {"width": w, "height": h, "maximized": self._max, "fullscreen": self.is_full}
            if state != self.settings["window"]:
                self.settings["window"] = state
        return False

    def reset_window(self):
        if self.is_full:
            self.unfullscreen()
        if self._max:
            self.unmaximize()
        self.resize(Settings.DEFAULTS["window"]["width"], Settings.DEFAULTS["window"]["height"])

    def _on_close(self, *_):
        for view in self.documents:
            view.save()
        if self._save_id:
            GLib.source_remove(self._save_id)
        self._save_window()
        return False

    # ---- settings -------------------------------------------------------------------------------

    def _desktop_settings(self):
        """GNOME's light/dark switch, when the desktop has one."""
        source = Gio.SettingsSchemaSource.get_default()
        schema = source.lookup("org.gnome.desktop.interface", True) if source else None
        if schema is None or not schema.has_key("color-scheme"):
            return None
        out = Gio.Settings.new("org.gnome.desktop.interface")
        out.connect("changed::color-scheme", lambda *_: self.apply_settings())
        return out

    def is_dark(self):
        theme = self.settings["theme"]
        if theme in ("dark", "light"):
            return theme == "dark"
        return self._system_theme.lower().endswith("-dark") or bool(
            self._interface and self._interface.get_string("color-scheme") == "prefer-dark")

    def _apply_theme(self):
        """Ubuntu's dark look is a theme of its own (Yaru-dark), so light needs the theme without that ending."""
        name = self._system_theme
        base = name[:-5] if name.lower().endswith("-dark") else name
        gs = Gtk.Settings.get_default()
        gs.set_property("gtk-theme-name", name if self.is_dark() else base)
        gs.set_property("gtk-application-prefer-dark-theme", self.is_dark())

    def apply_settings(self):
        self._apply_theme()
        for view in self.documents:
            view.apply_settings()

    def set_language(self, code):
        self.settings["language"] = code
        i18n.set_language(code)
        self.retranslate_texts()
        self.home.retranslate()
        for view in self.documents:
            view.retranslate()


class Application(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.window = None

    def _window(self):
        if self.window is None:
            settings = Settings()
            i18n.set_language(settings["language"] or i18n.system_language())
            css = Gtk.CssProvider()
            css.load_from_data(CSS)
            Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css,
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
