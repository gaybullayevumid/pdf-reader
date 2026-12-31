"""Small helpers shared by the window and the document view."""

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from .i18n import tr  # noqa: E402

NAVIGATION = ("home", "end", "page_up", "page_down", "prior", "next", "up", "down", "left", "right")


class Translated:
    """Remembers which texts a widget shows, so they can be set again when the language changes."""

    def __init__(self):
        self._texts = []

    def t(self, setter, key):
        self._texts.append((setter, key))
        setter(tr(key))

    def retranslate_texts(self):
        for setter, key in self._texts:
            setter(tr(key))

    def icon_button(self, icon, tip_key, action=None, target=None, toggle=False):
        """A flat icon button that runs an action; a toggle button shows the action's state."""
        b = Gtk.ToggleButton() if toggle else Gtk.Button()
        b.set_icon_name(first_icon(icon))
        b.set_focus_on_click(False)
        if target is not None:
            b.set_action_target_value(GLib.Variant("s", target))
        b.set_action_name(action)
        b.add_css_class("flat")
        self.t(b.set_tooltip_text, tip_key)  # also what screen readers say
        return b


def first_icon(names):
    """The first of the names the icon theme has."""
    if isinstance(names, str):
        return names
    theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
    return next((n for n in names if theme.has_icon(n)), names[-1])


def label(text="", *css, end=False, **props):
    out = Gtk.Label(label=text, **{"xalign": 0, **props})
    if end:
        out.set_ellipsize(Pango.EllipsizeMode.END)
    for name in css:
        out.add_css_class(name)
    return out


def row_of(*widgets, css=None, **props):
    out = Gtk.Box(**props)
    for w in widgets:
        out.append(w)
    if css:
        out.add_css_class(css)
    return out


def menu_of(*sections):
    """A menu from sections of (text, action, target or None)."""
    menu = Gio.Menu()
    for section in sections:
        part = Gio.Menu()
        for text, action, target in section:
            item = Gio.MenuItem.new(text, None)
            item.set_action_and_target_value(action, None if target is None else GLib.Variant("s", target))
            part.append_item(item)
        menu.append_section(None, part)
    return menu


def add_action(group, name, handler, state=None, param=False):
    """handler() or, with param, handler(text). A state makes it a toggle or radio action set by the caller."""
    kind = GLib.VariantType("s") if param else None
    action = Gio.SimpleAction.new(name, kind) if state is None else Gio.SimpleAction.new_stateful(name, kind, state)
    action.connect("activate", lambda _a, value: handler(value.get_string()) if param else handler())
    group.add_action(action)
    return action


def clear(container):
    while container.get_first_child():
        container.remove(container.get_first_child())


def shortcut(display, key, keycode, state):
    """(key name in lower case, ctrl, shift). Ctrl shortcuts work in every keyboard layout, Cyrillic included."""
    ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
    shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
    if ctrl and Gdk.keyval_to_unicode(key) > 0x7F:
        ok, _keys, values = display.map_keycode(keycode)
        key = next((v for v in values if 0x20 < v < 0x7F), key) if ok else key
    name = (Gdk.keyval_name(key) or "").lower()
    if name.startswith("kp_") and name[3:] in NAVIGATION:
        name = name[3:]
    return {"next": "page_down", "prior": "page_up"}.get(name, name), ctrl, shift
