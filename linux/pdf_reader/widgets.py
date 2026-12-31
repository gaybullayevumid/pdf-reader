"""Small helpers shared by the window and the document view."""

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402

from .i18n import tr  # noqa: E402

ELLIPSIZE_END = 3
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

    def icon_button(self, icon, tip_key, handler, toggle=False):
        b = Gtk.ToggleButton() if toggle else Gtk.Button()
        b.set_image(image(icon))
        b.set_relief(Gtk.ReliefStyle.NONE)
        b.set_focus_on_click(False)
        b.connect("clicked", lambda *_: handler())
        self.t(b.set_tooltip_text, tip_key)
        self.t(b.get_accessible().set_name, tip_key)
        return b


def image(icon):
    """An icon by name, or by a tuple of names of which the first available one is used."""
    names = (icon,) if isinstance(icon, str) else icon
    theme = Gtk.IconTheme.get_default()
    name = next((n for n in names if theme.has_icon(n)), names[-1])
    return Gtk.Image.new_from_icon_name(name, Gtk.IconSize.BUTTON)


def label(text="", css=None, **props):
    out = Gtk.Label(label=text, **{"xalign": 0, **props})
    if css:
        out.get_style_context().add_class(css)
    return out


def shortcut(ev):
    """(key name in lower case, ctrl, shift). Ctrl shortcuts work in every keyboard layout, Cyrillic included."""
    ctrl = bool(ev.state & Gdk.ModifierType.CONTROL_MASK)
    shift = bool(ev.state & Gdk.ModifierType.SHIFT_MASK)
    key = ev.keyval
    if ctrl and Gdk.keyval_to_unicode(key) > 0x7F:
        keymap = Gdk.Keymap.get_for_display(Gdk.Display.get_default())
        ok, _keys, values = keymap.get_entries_for_keycode(ev.hardware_keycode)
        key = next((v for v in values if 0x20 < v < 0x7F), key) if ok else key
    name = (Gdk.keyval_name(key) or "").lower()
    if name.startswith("kp_") and name[3:] in NAVIGATION:
        name = name[3:]
    return {"next": "page_down", "prior": "page_up"}.get(name, name), ctrl, shift
