"""Tests of the UI-independent parts: python3 -m unittest discover -s linux/tests"""

import json
import os
import re
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from pdf_reader import core, i18n, store  # noqa: E402


def page_text(text):
    """10 x 10 boxes, one line of text per 20 units."""
    boxes, x, y = [], 0, 0
    for c in text:
        boxes.append((x, y, x + 10, y + 10))
        x, y = (0, y + 20) if c == "\n" else (x + 10, y)
    return core.PageText(text, boxes)


class LayoutTests(unittest.TestCase):
    sizes = [(100, 200), (100, 200), (100, 200)]

    def test_continuous(self):
        layout = core.PageLayout(self.sizes, 1, core.CONTINUOUS, 300, 100, 10, 5)
        self.assertEqual(layout.tops, [10, 215, 420])
        self.assertEqual(layout.lefts, [100] * 3)
        self.assertEqual((layout.page_at(0), layout.page_at(214), layout.page_at(9999)), (0, 0, 2))

    def test_two_pages_share_a_row(self):
        layout = core.PageLayout(self.sizes, 1, core.TWO, 300, 100, 10, 5)
        self.assertEqual(layout.tops, [10, 10, 215])
        self.assertEqual(layout.page_at(50), 0)

    def test_single_page_fills_the_view(self):
        layout = core.PageLayout(self.sizes, 1, core.SINGLE, 300, 500, 10, 5)
        self.assertEqual(layout.tops, [10, 510, 1010])


class TextTests(unittest.TestCase):
    def test_carets_and_words(self):
        t = page_text("hello world\nsecond")
        self.assertEqual(t.caret_at(12, 5), 1)
        self.assertEqual(t.caret_at(5, 999), len(t))
        self.assertEqual(t.word_at(75, 5), (6, 11))
        self.assertEqual(t.word_at(500, 5), (0, 0))

    def test_rects_per_line(self):
        self.assertEqual(page_text("ab\ncd").rects(1, 4), [(10, 0, 20, 10), (0, 20, 10, 30)])

    def test_find(self):
        t = page_text("One two\nthree ONE")
        self.assertEqual(t.find_all("one"), [(0, 3), (14, 17)])
        self.assertEqual(t.find_all("two  three"), [(4, 13)])
        self.assertEqual(t.find_all("  "), [])
        self.assertEqual(page_text("O‘zbek").find_all("o'z"), [(0, 3)])

    def test_trim(self):
        self.assertEqual(page_text(" ab \n").trim(0, 999), (1, 3))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        os.environ["PDFREADER_DATA_DIR"] = self.dir.name

    def tearDown(self):
        del os.environ["PDFREADER_DATA_DIR"]
        self.dir.cleanup()

    def test_highlights_merge_and_persist(self):
        a = store.Annotations()
        text = "0123456789" * 2
        for start, end in ((0, 5), (3, 8), (12, 15)):
            a.highlight("/x.pdf", 1, start, end, lambda s, e: text[s:e])
        self.assertEqual([(h["start"], h["end"], h["text"]) for h in store.Annotations().highlights("/x.pdf", 1)],
                         [(0, 8, "01234567"), (12, 15, "234")])
        self.assertTrue(a.is_highlighted("/x.pdf", 1, 2, 7))
        self.assertFalse(a.is_highlighted("/x.pdf", 1, 6, 13))
        a.unhighlight("/x.pdf", 1, 2, 7)
        self.assertEqual(len(a.highlights("/x.pdf")), 1)

    def test_bookmarks(self):
        a = store.Annotations()
        self.assertTrue(a.toggle_bookmark("/x.pdf", 3))
        self.assertEqual(a.bookmarks("/x.pdf"), [3])
        self.assertFalse(a.toggle_bookmark("/x.pdf", 3))
        self.assertFalse(store.Annotations().has("/x.pdf"))

    def test_library_forgets_only_plain_documents(self):
        lib = store.Library(store.Annotations())
        lib.MAX = 2
        lib.touch("/star.pdf", 1)
        lib.toggle_favorite("/star.pdf")
        for name in "abc":
            lib.touch(f"/{name}.pdf", 1)
        self.assertEqual({i["path"] for i in lib.items}, {"/star.pdf", "/b.pdf", "/c.pdf"})
        self.assertEqual([i["path"] for i in lib.select("all", "B")], ["/b.pdf"])

    def test_damaged_file_is_kept_aside(self):
        path = os.path.join(self.dir.name, "library.json")
        with open(path, "w") as f:
            f.write("{oops")
        self.assertEqual(store.Library().items, [])
        self.assertTrue(os.path.exists(path + ".broken"))


class IconTests(unittest.TestCase):
    def test_icons_are_not_damaged(self):
        """Git once converted their line endings, which breaks a PNG."""
        icons = os.path.join(os.path.dirname(HERE), "packaging", "icons")
        for size in os.listdir(icons):
            with open(os.path.join(icons, size, "pdf-reader.png"), "rb") as f:
                self.assertEqual(f.read(8), b"\x89PNG\r\n\x1a\n", size)


class TranslationTests(unittest.TestCase):
    def test_every_used_key_exists(self):
        """The strings are shared with the Windows app, so a key removed there must not break Linux."""
        root = os.path.dirname(HERE)
        with open(os.path.join(root, "..", "Localization", "Strings", "en.json"), encoding="utf-8-sig") as f:
            known = json.load(f)
        groups = {k.split(".")[0] for k in known}
        used = set()
        for name in os.listdir(os.path.join(root, "pdf_reader")):
            if name.endswith(".py"):
                with open(os.path.join(root, "pdf_reader", name), encoding="utf-8") as f:
                    used |= {k for k in re.findall(r'"([a-z]+(?:\.[A-Za-z]+)+)"', f.read()) if k.split(".")[0] in groups and not k.endswith(".json")}
        used |= {f"lib.{k}.{p}" for k in ("recent", "all", "favorites", "bookmarks")
                 for p in ("title", "emptyTitle", "emptyDesc")}
        used |= {f"status.{m}" for m in core.MODES} | {f"pane.{t}" for t in ("pages", "contents", "notes")}
        self.assertGreater(len(used), 50)
        self.assertEqual(sorted(k for k in used if k not in known), [])

    def test_unknown_language_falls_back(self):
        self.assertIn(i18n.resolve("xx"), i18n.CODES)


if __name__ == "__main__":
    unittest.main()
