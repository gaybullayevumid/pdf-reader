"""UI-independent logic: page layout, page text and highlight rules (the counterpart of Core/ in the Windows app)."""

import bisect

CONTINUOUS, SINGLE, TWO = "continuous", "single", "two"
MODES = (SINGLE, CONTINUOUS, TWO)


# ---- page layout --------------------------------------------------------------------------------

def per_row(mode):
    return 2 if mode == TWO else 1


def row_start(page, mode):
    return page - page % per_row(mode)


def row_size(sizes, mode, page, gap):
    """Unzoomed size of the row holding a page, including the gap between two pages."""
    start = row_start(page, mode)
    row = sizes[start:start + per_row(mode)]
    return sum(w for w, _ in row) + gap * (len(row) - 1), max(h for _, h in row)


def max_row_width(sizes, mode, gap):
    return max((row_size(sizes, mode, i, gap)[0] for i in range(0, len(sizes), per_row(mode))), default=1.0)


class PageLayout:
    """Where every page sits. Pages of a row share their top, so the tops stay sorted."""

    def __init__(self, sizes, scale, mode, view_w, view_h, padding, gap):
        self.tops, self.lefts = [], []
        step = per_row(mode)
        self.width = max(max_row_width(sizes, mode, gap) * scale + 2 * padding, view_w)
        y = total = float(padding)
        for start in range(0, len(sizes), step):
            row_w, row_h = (v * scale for v in row_size(sizes, mode, start, gap))
            x = max(padding, (self.width - row_w) / 2)
            for w, _ in sizes[start:start + step]:
                self.tops.append(y)
                self.lefts.append(x)
                x += (w + gap) * scale
            if mode == SINGLE:  # every page gets at least a full screen, so only one is visible
                total = y - padding + max(row_h + 2 * padding, view_h)
                y = total + padding
            else:
                total = y + row_h + padding
                y += row_h + gap
        self.total = max(total, 2 * padding)

    def page_at(self, y):
        """First page of the last row whose top is at or above y."""
        if not self.tops:
            return 0
        i = max(bisect.bisect_right(self.tops, y) - 1, 0)
        return bisect.bisect_left(self.tops, self.tops[i])


# ---- text ---------------------------------------------------------------------------------------

_APOSTROPHES = {ord(c): "'" for c in "‘’ʻʼ`"}  # Uzbek o‘ / g‘ is typed in many ways


def _fold(text):
    """Lower case, with breaks as spaces; always the same length as the input."""
    out = []
    for c in text.translate(_APOSTROPHES):
        low = c.lower()
        out.append(" " if c.isspace() else low if len(low) == 1 else c)
    return "".join(out)


def find_in(text, query):
    """Every occurrence of the query as [start, end); see PageText.find_all."""
    needle = " ".join(_fold(query).split())
    if not needle:
        return []
    hay, out, at = _fold(text), [], 0
    while True:
        at = hay.find(needle, at)
        if at < 0:
            return out
        out.append((at, at + len(needle)))
        at += len(needle)


class PageText:
    """The text of one page with a box (x1, y1, x2, y2) per character. Carets are character boundaries."""

    def __init__(self, text, boxes):
        n = min(len(text), len(boxes))
        self.text, self.boxes = text[:n], boxes[:n]
        self.lines = []  # (start, end, box)
        start = 0
        for i in range(n + 1):
            if i == n or self.text[i] == "\n":
                if i > start:
                    self.lines.append((start, i, self._union(start, i)))
                start = i + 1

    def __len__(self):
        return len(self.text)

    def _union(self, start, end):
        part = self.boxes[start:end]
        return (min(b[0] for b in part), min(b[1] for b in part), max(b[2] for b in part), max(b[3] for b in part))

    def over_text(self, x, y):
        return any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for _, _, b in self.lines)

    def caret_at(self, x, y):
        """The caret nearest to a point: 0 above all text, the end below it."""
        if not self.lines or all(y < b[1] for _, _, b in self.lines):
            return 0
        if all(y > b[3] for _, _, b in self.lines):
            return len(self)

        def distance(line):
            b = line[2]
            return max(b[1] - y, y - b[3], 0) * 1000 + max(b[0] - x, x - b[2], 0)

        start, end, _ = min(self.lines, key=distance)
        for i in range(start, end):
            if x < (self.boxes[i][0] + self.boxes[i][2]) / 2:
                return i
        return end

    def word_at(self, x, y):
        hit = next((i for i, b in enumerate(self.boxes)
                    if self.text[i] != "\n" and b[0] <= x <= b[2] and b[1] <= y <= b[3]), None)
        if hit is None:
            return 0, 0
        if not self.text[hit].isalnum():
            return hit, hit + 1
        start, end = hit, hit + 1
        while start > 0 and self.text[start - 1].isalnum():
            start -= 1
        while end < len(self) and self.text[end].isalnum():
            end += 1
        return start, end

    def rects(self, start, end):
        """One box per line covering [start, end)."""
        out = []
        for a, b, box in self.lines:
            lo, hi = max(start, a), min(end, b)
            if lo < hi:
                part = self._union(lo, hi)
                out.append((part[0], box[1], part[2], box[3]))
        return out

    def trim(self, start, end):
        """The range without spaces and line breaks at its ends."""
        start, end = max(start, 0), min(end, len(self))
        while start < end and self.text[start].isspace():
            start += 1
        while end > start and self.text[end - 1].isspace():
            end -= 1
        return start, end

    def find_all(self, query):
        """Every occurrence as [start, end), ignoring case; a phrase may wrap onto the next line."""
        return find_in(self.text, query)


# ---- highlights ---------------------------------------------------------------------------------

def overlaps(a, b):
    return a[0] < b[1] and b[0] < a[1]


def covers(ranges, target):
    """True when all of target is inside the ranges."""
    if target[1] <= target[0]:
        return False
    reached = target[0]
    for start, end in sorted(ranges):
        if start > reached:
            break
        reached = max(reached, end)
        if reached >= target[1]:
            return True
    return False


def merge(touched, target):
    return min([target[0]] + [r[0] for r in touched]), max([target[1]] + [r[1] for r in touched])
