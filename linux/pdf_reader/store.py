"""Settings, library and annotations, stored as JSON under the XDG directories. Writes are atomic."""

import hashlib
import json
import os
import time

from . import core


def _dir(env, fallback):
    base = os.environ.get("PDFREADER_DATA_DIR")
    if base:
        return base
    root = os.environ.get(env) or os.path.expanduser(fallback)
    return os.path.join(root, "pdf-reader")


def config_dir():
    return _dir("XDG_CONFIG_HOME", "~/.config")


def data_dir():
    return _dir("XDG_DATA_HOME", "~/.local/share")


COVER_SIZE = 360


def cover_path(path):
    """Where the first page's picture of a document is cached."""
    name = hashlib.sha1(os.fsencode(path)).hexdigest() + f"-{COVER_SIZE}.png"
    return os.path.join(_dir("XDG_CACHE_HOME", "~/.cache"), "covers", name)


def _read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, type(default)):
            return data
    except OSError:
        return default
    except ValueError:
        pass
    try:  # keep a damaged file aside instead of overwriting it
        os.replace(path, path + ".broken")
    except OSError:
        pass
    return default


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


class Settings:
    DEFAULTS = {"theme": "system", "language": "", "remember_window": True,
                "side_pane": True, "side_tab": "pages", "night": False,
                "window": {"width": 1100, "height": 760, "maximized": False, "fullscreen": False}}

    def __init__(self):
        self.path = os.path.join(config_dir(), "settings.json")
        data = _read(self.path, {})
        self.data = {**self.DEFAULTS, **(data if isinstance(data, dict) else {})}
        window = {**self.DEFAULTS["window"], **(self.data.get("window") or {})}
        window["width"] = min(max(int(window["width"] or 0), 640), 10000)
        window["height"] = min(max(int(window["height"] or 0), 420), 10000)
        self.data["window"] = window

    def __getitem__(self, key):
        return self.data[key]

    def __setitem__(self, key, value):
        self.data[key] = value
        self.save()

    def save(self):
        try:
            _write(self.path, self.data)
        except OSError:
            pass


class Annotations:
    """Bookmarks and highlights per document. Highlights are character ranges of a page's text."""

    def __init__(self):
        self.path = os.path.join(data_dir(), "annotations.json")
        self.docs = {k: v for k, v in _read(self.path, {}).items() if isinstance(v, dict)}

    def _save(self, path):
        doc = self.docs.get(path)
        if doc is not None and not doc.get("bookmarks") and not doc.get("highlights"):
            del self.docs[path]
        try:
            _write(self.path, self.docs)
        except OSError:
            pass

    def _list(self, path, kind):
        return self.docs.setdefault(path, {}).setdefault(kind, [])

    def has(self, path):
        doc = self.docs.get(path) or {}
        return bool(doc.get("bookmarks") or doc.get("highlights"))

    def bookmarks(self, path):
        return sorted((self.docs.get(path) or {}).get("bookmarks", []))

    def highlights(self, path, page=None):
        found = (self.docs.get(path) or {}).get("highlights", [])
        return sorted((h for h in found if page is None or h["page"] == page), key=lambda h: (h["page"], h["start"]))

    def toggle_bookmark(self, path, page):
        """Returns True when the page is bookmarked afterwards."""
        marks = self._list(path, "bookmarks")
        added = page not in marks
        marks.append(page) if added else marks.remove(page)
        self._save(path)
        return added

    def is_highlighted(self, path, page, start, end):
        return core.covers([(h["start"], h["end"]) for h in self.highlights(path, page)], (start, end))

    def highlight(self, path, page, start, end, text_of):
        """Adds a highlight, joined with the ones it touches. text_of(start, end) gives the text of a range."""
        touched = [h for h in self.highlights(path, page) if core.overlaps((h["start"], h["end"]), (start, end))]
        start, end = core.merge([(h["start"], h["end"]) for h in touched], (start, end))
        items = self._list(path, "highlights")
        items[:] = [h for h in items if h not in touched]
        items.append({"page": page, "start": start, "end": end, "text": text_of(start, end)})
        self._save(path)

    def unhighlight(self, path, page, start, end):
        """Removes every highlight that touches the range."""
        items = self._list(path, "highlights")
        items[:] = [h for h in items
                    if h["page"] != page or not core.overlaps((h["start"], h["end"]), (start, end))]
        self._save(path)


class Library:
    """Recent documents, favorites and how each one was last shown."""

    MAX = 200

    def __init__(self, annotations=None):
        self.path = os.path.join(data_dir(), "library.json")
        self.annotations = annotations
        self.items = [i for i in _read(self.path, []) if isinstance(i, dict) and i.get("path")]

    def save(self):
        try:
            _write(self.path, self.items)
        except OSError:
            pass

    def get(self, path):
        return next((i for i in self.items if i["path"] == path), None)

    def touch(self, path, size):
        item = self.get(path)
        if item is None:
            item = {"path": path, "favorite": False, "page": 0}
            self.items.append(item)
        item["opened"] = time.time()
        item["size"] = size
        self.items.sort(key=lambda i: i.get("opened", 0), reverse=True)
        # only documents without a star or notes are forgotten
        self.items = [i for n, i in enumerate(self.items) if n < self.MAX or i.get("favorite") or
                      (self.annotations and self.annotations.has(i["path"]))]
        self.save()
        return item

    def set_view(self, path, **view):
        """Remembers page, page count, zoom, fit, mode and rotation."""
        item = self.get(path)
        if item is not None and any(item.get(k) != v for k, v in view.items()):
            item.update(view)
            self.save()

    def toggle_favorite(self, path):
        item = self.get(path)
        if item is not None:
            item["favorite"] = not item.get("favorite", False)
            self.save()

    def remove(self, path):
        self.items = [i for i in self.items if i["path"] != path]
        self.save()
        try:
            os.remove(cover_path(path))
        except OSError:
            pass

    def select(self, kind, query=""):
        """Items for a library page: recent, favorites, bookmarks or all."""
        items = list(self.items)
        if kind == "favorites":
            items = [i for i in items if i.get("favorite")]
        elif kind == "bookmarks":
            items = [i for i in items if self.annotations and self.annotations.has(i["path"])]
        elif kind == "all":
            items.sort(key=lambda i: os.path.basename(i["path"]).casefold())
        words = query.casefold().split()
        return [i for i in items if all(w in os.path.basename(i["path"]).casefold() for w in words)]
