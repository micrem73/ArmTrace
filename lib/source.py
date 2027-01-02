"""The source volumes as the SQL side reads them.

One table's pages are found through `Out/<year>/tablesindex.sqlite`
(`segments`), in the original volumes under `In/<year>/`, never in the split
PDFs: those drop the tagged structure, page labels and bookmarks of the source
(DECISIONS.md 2026-10-17). The catalogue and the extractor both read through
here, so they cannot disagree on what belongs to a table.

A `SourcePage` stands in for a pymupdf page wherever `lib/geometry` reads one
(`get_texttrace`, `get_drawings`, `get_text`). It does two things a raw page
does not:

  * on a cut page (a relation exhibit sharing its page with prose or another
    exhibit) it keeps only what lies inside the table's clip, the band the
    splitter cut, stored in source coordinates (`segments.clip`), and, as the
    splitter does, only text written along the page's dominant direction: the
    volume's running header runs across a rotated exhibit inside its band;
  * it decodes the garbled MAE fonts through `lib/glyphs`. A glyph the map
    cannot name stays as printed, a Private Use Area code point, so it is
    carried flagged and never guessed (`glyphs.undecoded`).
"""
import hashlib
import json
import math
import re
import sqlite3
from collections import Counter
from pathlib import Path

import pymupdf

from lib import glyphs, layout, rules

REPORTS_DIR = "In"

# A grid drawn as a picture (rule `image_rules`): read off the rendered page.
PICTURE_DPI = 200
PICTURE_SHARE = 0.25            # of the page one picture covers
PICTURE_TEXT = 200              # characters: a scan with no text layer has fewer
PICTURE_FLOOR = 25.0            # pt: no glyph stroke runs this far along a line
PICTURE_WALL = 10.0             # pt: nor stands this tall
PICTURE_THICK = 3.0             # pt: wider than this is shading, not a rule
_DARK = bytes(1 if value < 200 else 0 for value in range(256))


def picture_rules(page):
    """The long thin dark lines of a page whose grid is a bitmap under its text
    (2022 MAE N1-P2), as stroked line drawings; [] for any other page."""
    area = abs(page.rect)
    if (not any(abs(pymupdf.Rect(i["bbox"])) > PICTURE_SHARE * area
                for i in page.get_image_info())
            or sum(len(s["chars"]) for s in page.get_texttrace()) < PICTURE_TEXT
            or len(page.get_drawings()) > 20):
        return []
    pix = page.get_pixmap(dpi=PICTURE_DPI, colorspace=pymupdf.csGRAY)
    dark, w, h = pix.samples.translate(_DARK), pix.width, pix.height
    pt = 72 / PICTURE_DPI
    back = page.derotation_matrix
    out = []
    for across, count, line, length in (
            (True, h, lambda y: dark[y * w:(y + 1) * w], PICTURE_FLOOR),
            (False, w, lambda x: dark[x::w], PICTURE_WALL)):
        run = re.compile(b"\x01{%d,}" % round(length / pt))
        open_, done = [], []                # [first line, last line, from, to]
        for at in range(count):
            for m in run.finditer(line(at)):
                for seg in open_:
                    if seg[1] >= at - 1 and m.start() < seg[3] and seg[2] < m.end():
                        seg[1], seg[2], seg[3] = at, min(seg[2], m.start()), max(seg[3], m.end())
                        break
                else:
                    open_.append([at, at, m.start(), m.end()])
            done += [seg for seg in open_ if seg[1] < at]
            open_ = [seg for seg in open_ if seg[1] >= at]
        for first, last, a, b in done + open_:
            if (last - first + 1) * pt > PICTURE_THICK:
                continue
            c = (first + last + 1) / 2
            p1, p2 = ((a, c), (b, c)) if across else ((c, a), (c, b))
            p1, p2 = (pymupdf.Point(x * pt, y * pt) * back for x, y in (p1, p2))
            out.append({"type": "s", "color": (0.0, 0.0, 0.0), "fill": None,
                        "items": [("l", p1, p2)],
                        "rect": pymupdf.Rect(p1, p2).normalize()})
    return out


class SourcePage:
    """A source page, clipped and decoded, in place of a pymupdf page."""

    def __init__(self, doc, pdf_page, printed_page, clip=None):
        self.doc = doc
        self.page = doc[pdf_page - 1]
        self.pdf_page = pdf_page
        self.printed_page = printed_page
        self.clip = pymupdf.Rect(clip) if clip else None
        self.maps = glyphs.page_maps(doc, self.page)
        self.cid_maps = glyphs.cid_maps(doc, self.page)
        self.direction = self._dominant() if self.clip else None
        self._pictured = None

    @property
    def rect(self):
        return self.clip or self.page.rect

    def _inside(self, rect):
        if self.clip is None:
            return True
        r = pymupdf.Rect(rect)
        return self.clip.contains(pymupdf.Point((r.x0 + r.x1) / 2,
                                                (r.y0 + r.y1) / 2))

    def _dominant(self):
        """The writing direction most characters follow, as emit's
        drop_minority_direction counts it."""
        tally = Counter()
        for span in self.page.get_texttrace():
            tally[_direction(span.get("dir", (1.0, 0.0)))] += len(span.get("chars") or ())
        return tally.most_common(1)[0][0] if tally else None

    def _along(self, direction):
        return self.direction is None or _direction(direction) == self.direction

    def get_texttrace(self, across=False):
        """The page's spans in the table's direction, glyphs decoded and inside
        the clip; `across`: those printed across it instead (T13's rotated
        `Categoria (Military List)`)."""
        spans = []
        main = (self.direction or self._dominant()) if across else None
        for span in self.page.get_texttrace():
            direction = span.get("dir", (1.0, 0.0))
            if (_direction(direction) == main) if across else not self._along(direction):
                continue
            fmap = self.maps.get(span.get("font"))
            cids = self.cid_maps.get(span.get("font"))
            chars = []
            for ch in span.get("chars") or ():
                if not self._inside(ch[3]):
                    continue
                if cids and ch[1] in cids:
                    ch = (ord(cids[ch[1]]),) + tuple(ch[1:])
                elif fmap:
                    text = fmap.get(chr(ch[0]))
                    if text and len(text) == 1:
                        ch = (ord(text),) + tuple(ch[1:])
                chars.append(ch)
            if chars:
                spans.append({**span, "chars": chars})
        return spans

    def get_drawings(self):
        drawings = self.page.get_drawings()
        if rules.on("image_rules"):
            if self._pictured is None:
                self._pictured = picture_rules(self.page)
            drawings = drawings + self._pictured
        return [d for d in drawings if self._inside(d["rect"])]

    def get_text(self, option="text", **kwargs):
        if option != "text":
            raise ValueError(f"SourcePage.get_text: only 'text', not {option!r}")
        d = self.page.get_text("dict", clip=self.clip, **kwargs)
        d = glyphs.decode_spans(self.doc, self.page, rawdict=d)
        for b in d.get("blocks", []):
            b["lines"] = [ln for ln in b.get("lines", []) if self._along(ln["dir"])]
        return "\n".join("".join(s["text"] for s in ln["spans"])
                         for b in d.get("blocks", []) for ln in b.get("lines", []))


def _direction(d):
    length = math.hypot(d[0], d[1]) or 1.0
    return (round(d[0] / length, 3), round(d[1] / length, 3))


def segments(year, key, root="."):
    """The rows of `tablesindex.segments` for one table, in order."""
    db = sqlite3.connect(layout.index_sqlite(year, root))
    db.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in db.execute(
            "SELECT * FROM segments WHERE year=? AND key=? ORDER BY seq",
            (str(year), key))]
    finally:
        db.close()


def table_keys(year, root="."):
    """Every table of the year that has pages, in index order."""
    db = sqlite3.connect(layout.index_sqlite(year, root))
    try:
        return [k for (k,) in db.execute(
            "SELECT DISTINCT key FROM segments WHERE year=? ORDER BY rowid",
            (str(year),))]
    finally:
        db.close()


_DOCS = {}


def open_volume(year, name, sha256, root="."):
    """The source volume, opened once, refused if its bytes are not the ones
    the table index was built from."""
    path = Path(root, REPORTS_DIR, str(year), name)
    if path not in _DOCS:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != sha256:
            raise ValueError(f"{path}: SHA-256 {digest[:12]}… is not the "
                             f"{sha256[:12]}… the table index was built from")
        _DOCS[path] = pymupdf.open(path)
    return _DOCS[path]


def table_pages(year, key, root="."):
    """Every source page of table `key`, as SourcePage, in reading order."""
    pages = []
    for seg in segments(year, key, root):
        doc = open_volume(year, seg["source_file"], seg["sha256"], root)
        clips = json.loads(seg["clip"]) if seg.get("clip") else {}
        for p in range(seg["pdf_from"], seg["pdf_to"] + 1):
            printed = (seg["printed_from"] + p - seg["pdf_from"]
                       if seg["printed_from"] is not None else None)
            if seg["cut"] and str(p) not in clips:
                raise ValueError(f"{key}: cut page {p} has no clip; "
                                 f"rebuild the table index")
            pages.append(SourcePage(doc, p, printed, clips.get(str(p))))
    return pages
