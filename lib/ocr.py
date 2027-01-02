"""Scanned table pages (no text layer), read by OCR (maintainer, 2026-12-31).

`python3 -m lib.ocr 2024 <volume.pdf> <pdf page>...` reads each page: turned
upright, cut into columns at its drawn vertical rules, each column's body read
by tesseract on its own (`--grid`: a fully ruled table, whose rows are its rules too). The words are kept in git under `Out/ocr/`, and the
extraction reads them from there: tesseract runs once per page.
"""
import csv
import io
import os
import re
import statistics
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from lib import rules

DPI, PSM, LANG = 400, 6, "ita"
DATA = Path(__file__).parent / "data"


def folder(year, root="."):
    found = sorted(Path(root, "Out", "ocr", str(year)).glob(f"tess*-{LANG}-psm{PSM}-{DPI}dpi"))
    return found[-1] if found else None


def path(year, volume, page, root="."):
    where = folder(year, root)
    file = where / f"{Path(volume).stem}.p{page}.tsv" if where else None
    return file if file and file.exists() else None


def _runs(flags):
    """[(first, last)] of the true stretches."""
    out, start = [], None
    for i, on in enumerate(list(flags) + [False]):
        if on and start is None:
            start = i
        elif not on and start is not None:
            out.append((start, i - 1))
            start = None
    return out


def _tesseract(image, *args):
    with tempfile.NamedTemporaryFile(suffix=".png") as tmp:
        image.save(tmp.name)
        return subprocess.run(["tesseract", tmp.name, "stdout", *args], check=True,
                              capture_output=True, text=True).stdout


RULE = -1       # the column of a horizontal rule's line in a grid page's TSV


def _upright(pdf, page):
    from PIL import Image
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["pdftoppm", "-r", str(DPI), "-f", str(page), "-l", str(page), "-gray",
                        "-png", "-singlefile", str(pdf), f"{tmp}/p"], check=True)
        image = Image.open(f"{tmp}/p.png").convert("L")
        osd = _tesseract(image, "--psm", "0", "-l", "osd")
        turn = re.search(r"Rotate: (\d+)", osd)
        sure = re.search(r"Orientation confidence: ([\d.]+)", osd)
        # Half a turn on a doubtful guess is a wrong one (2023 p932, 0.8).
        doubtful = rules.on("ocr_doubtful_half_turn") and turn and turn.group(1) == "180" and sure and float(sure.group(1)) < 2
        if turn and int(turn.group(1)) and not doubtful:
            image = image.rotate(-int(turn.group(1)), expand=True)
    return image


def _groups(values, gap):
    out = []
    for v in values:
        if out and v - out[-1][-1] <= gap:
            out[-1].append(v)
        else:
            out.append([v])
    return out


def _stroke(flags, gap=6):
    """(length, first, last) of the longest stretch, small breaks bridged."""
    best, start, last = (0, 0, 0), None, None
    for i, on in enumerate(flags):
        if on:
            if start is None or i - last > gap:
                start = i
            last = i
            best = max(best, (last - start, start, last))
    return best


def read_grid(pdf, page):
    """[(column, y, x, text)] of a fully ruled table (the Difesa annexes), and a
    `RULE` line for each horizontal rule: a record is what stands between two."""
    from PIL import Image, ImageDraw, ImageFilter
    image = _upright(pdf, page)
    dark = image.point(lambda p: 255 if p < 170 else 0)
    width, height = image.size
    thick = dark.filter(ImageFilter.MaxFilter(3))
    # A wall: one long unbroken stroke down the page.
    strokes = {}
    flipped = thick.transpose(Image.TRANSPOSE).tobytes()
    for x in range(width):
        column = flipped[x * height:(x + 1) * height]
        if column.count(255) > height * 0.06:
            stroke = _stroke(column)
            if stroke[0] > height * 0.06:
                strokes[x] = stroke
    if len(_groups(sorted(strokes), 40)) < 3:
        raise ValueError(f"p{page}: no ruled columns found")
    left, right = min(strokes), max(strokes)
    top = min(strokes[x][1] for x in strokes)
    bottom = max(strokes[x][2] for x in strokes)
    # A paler scan (2022): horizontal rules broken or grey, found with a higher
    # cut and a shorter share of the line. The walls keep the usual cut.
    cut, share = (200, 0.5) if rules.on("ocr_faint_rules") else (170, 0.7)
    flat = thick if cut == 170 else image.point(
        lambda p: 255 if p < cut else 0).filter(ImageFilter.MaxFilter(3))
    inside = flat.crop((left, 0, right, height)).resize((1, height), Image.BOX).tobytes()
    floors = [g[len(g) // 2] for g in _groups(
        [y for y in range(max(top - 8, 0), min(bottom + 9, height)) if inside[y] > 255 * share], 8)]
    if len(floors) < 2:
        raise ValueError(f"p{page}: no ruled rows found")
    if rules.on("ocr_faint_rules"):
        floors = _filled(floors, inside)
    if rules.on("ocr_faint_rules"):
        # The scanned sheet's own edge is a long stroke too, right of the grid:
        # no horizontal rule runs to it.
        while len(groups := _groups(sorted(strokes), 40)) > 3:
            mid = (groups[-2][-1] + groups[-1][0]) // 2
            if 2 * sum(flat.getpixel((mid, y)) > 0 for y in floors) >= len(floors):
                break
            for x in groups[-1]:
                del strokes[x]
        right = max(strokes)
    clean = image.copy()
    paint = ImageDraw.Draw(clean)
    for y in floors:
        paint.rectangle((left, y - 4, right, y + 4), fill=255)
    for x, (_n, y0, y1) in strokes.items():     # the walls too: text may touch one
        paint.line((x, y0, x, y1), fill=255)
    out = [(RULE, y, 0, "-") for y in floors]
    for first, last, here in _segments(strokes, floors):
        for col, (a, b) in enumerate(zip(here, here[1:])):
            out += _read_column(clean, col, a[-1] + 1, first, b[0] - 1, last)
    return out


def _filled(floors, inside):
    """The rules with the missing ones put back: a band some rows tall is cut at
    the darkest line near each row's expected foot."""
    pitch = statistics.median(b - a for a, b in zip(floors, floors[1:]))
    # A line of text dense enough passes for a rule: too near the last one.
    kept = floors[:1]
    for y in floors[1:]:
        if y - kept[-1] > 0.75 * pitch:
            kept.append(y)
    floors = kept
    out = floors[:1]
    for a, b in zip(floors, floors[1:]):
        n = round((b - a) / pitch)
        for k in range(1, n if b - a > 1.6 * pitch else 1):
            at = a + k * (b - a) // n
            out.append(max(range(at - 10, at + 11), key=lambda y: (inside[y], -abs(y - at))))
        out.append(b)
    return out


def _segments(strokes, floors):
    """[(top, bottom, walls)]: the stretches of a grid between two floors drawn
    with the same walls. Two grids pasted a little out of line (Difesa 4 p944)
    are two stretches, each read inside its own walls. A band whose walls are
    not as many as most bands' keeps the stretch's."""
    drawn = []
    for a, b in zip(floors, floors[1:]):
        mid = (a + b) // 2
        drawn.append(_groups([x for x in sorted(strokes)
                              if strokes[x][1] <= mid <= strokes[x][2]], 40))
    count = statistics.mode(len(here) for here in drawn)
    out = []
    for (a, b), here in zip(zip(floors, floors[1:]), drawn):
        same = out and (len(here) != count or all(
            abs(u[0] - v[0]) <= 12 for u, v in zip(here, out[-1][2])))
        if same:
            out[-1][1] = b
        elif len(here) == count:
            out.append([a, b, here])
    if not out:
        raise ValueError("no band with every wall")
    out[0][0] = floors[0]
    return out


FAINT = 120     # a printed word's darkest pixel is blacker than this


def _read_column(image, col, x0, top, x1, bottom):
    out = []
    tsv = _tesseract(image.crop((x0, top, x1, bottom)), "--psm", str(PSM), "-l", LANG, "tsv")
    for r in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        if r["level"] == "5" and r["text"] and r["text"].strip():
            left, up, wide, tall = (int(r[k]) for k in ("left", "top", "width", "height"))
            ink = image.crop((x0 + left, top + up, x0 + left + wide, top + up + tall))
            if ink.getextrema()[0] > FAINT:  # shows through from behind, not printed here
                continue
            y = top + int(r["top"]) + int(r["height"]) // 2
            out.append((col, y, x0 + int(r["left"]), r["text"].strip()))
    return out


def read_text(pdf, page):
    """[(0, y, x, text)]: a page of running text (the register lists), unruled."""
    image = _upright(pdf, page)
    return _read_column(image, 0, 0, 0, image.width, image.height)


def lines(year, volume, page, root="."):
    """The words of a page of text read by OCR as [(x, y, text)] in points,
    line by line, or None."""
    file = path(year, volume, page, root)
    if file is None:
        return None
    with open(file, encoding="utf-8") as fh:
        words = [(int(r["x"]) * 72 / DPI, int(r["y"]) * 72 / DPI, r["text"])
                 for r in csv.DictReader(fh, delimiter="\t", quoting=csv.QUOTE_NONE)]
    fixes = _fixes(year, volume, page)
    seen, out = Counter(), []
    for x, y, t in words:
        seen[t] += 1            # a row above 0 names that occurrence of the word
        out.append((x, y, fixes.get((seen[t], 0, t), fixes.get((0, 0, t), t))))
    return out


def read_page(pdf, page):
    """[(column, y, x, text)] of the table's body on one scanned page."""
    from PIL import Image
    image = _upright(pdf, page)
    dark = image.point(lambda p: 255 if p < 160 else 0)
    width, height = image.size
    # A rule is ink along most of a line of pixels: its mean, at one pixel wide.
    tall = dark.resize((width, 1), Image.BOX).tobytes()
    wide = dark.resize((1, height), Image.BOX).tobytes()
    floors = _runs(v > 255 * 0.5 for v in wide)
    if len(floors) < 3:
        raise ValueError(f"p{page}: no header and bottom rules found")
    # The frame's own width: the page header's rules stand outside it.
    # The table ends where its rules do (over all of them: a scanned rule has gaps).
    long = [r for a, b in floors
            for r in _runs(dark.crop((0, a, width, b + 1)).resize((width, 1), Image.BOX).tobytes())
            if r[1] - r[0] > 200]
    right = max(b for _a, b in long)      # a skewed rule's left end is not to be trusted
    tall = dark.resize((width, 1), Image.BOX).tobytes()
    wide = dark.resize((1, height), Image.BOX).tobytes()
    floors = _runs(v > 255 * 0.5 for v in wide)
    if len(floors) < 3:
        raise ValueError(f"p{page}: no header and bottom rules found")
    # The frame's own width: the page header's rules stand outside it.
    band = dark.crop((0, floors[1][0], width, floors[1][1] + 1)).resize((width, 1), Image.BOX)
    left, right = max(_runs(band.tobytes()), key=lambda r: r[1] - r[0])   # the rule's own ends
    tall = dark.resize((width, 1), Image.BOX).tobytes()
    walls = []
    for a, b in _runs(v > 255 * 0.45 for v in tall):
        if a > right + 20:
            continue
        if walls and a - walls[-1][1] < 40:
            walls[-1] = (walls[-1][0], b)      # one rule, drawn thick or twice
        else:
            walls.append((a, b))
    if len(walls) < 3:
        raise ValueError(f"p{page}: no ruled columns found")
    top, bottom = floors[1][1] + 4, floors[-1][0] - 4
    out = []
    for col, (a, b) in enumerate(zip(walls, walls[1:])):
        x0 = a[1] + 6
        body = image.crop((x0, top, b[0] - 6, bottom))
        tsv = _tesseract(body, "--psm", str(PSM), "-l", LANG, "tsv")
        for r in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
            if r["level"] == "5" and r["text"] and r["text"].strip():
                y = top + int(r["top"]) + int(r["height"]) // 2
                out.append((col, y, x0 + int(r["left"]), r["text"].strip()))
    return out


def columns(year, volume, page, root="."):
    """The scanned page's column count, or None (not read by OCR)."""
    file = path(year, volume, page, root)
    if file is None:
        return None
    with open(file, encoding="utf-8") as fh:
        next(fh)
        return 1 + max(int(line.split("\t", 1)[0]) for line in fh)


def rows(year, volume, page, kinds, root="."):
    """The page's records, one list of cell texts each, or None (not a scanned
    page read by OCR). `kinds`: the printed columns' types. A record stands
    where its last amount does (the second to last column of the Dogane M
    tables); the words of the other columns belong to the record they are
    level with, a wrapped description running down from it."""
    file = path(year, volume, page, root)
    if file is None:
        return None
    with open(file, encoding="utf-8") as fh:
        words = [(int(r["column"]), int(r["y"]), int(r["x"]), r["text"])
                 for r in csv.DictReader(fh, delimiter="\t", quoting=csv.QUOTE_NONE)]
    floors = sorted(y for c, y, _x, _t in words if c == RULE)
    words = [w for w in words if w[0] != RULE]
    if not len(kinds) - 1 <= 1 + max(w[0] for w in words) <= len(kinds):  # blank last column
        raise ValueError(f"{file}: {1 + max(w[0] for w in words)} columns, {len(kinds)} agreed")
    cells = _between(floors, words, kinds) if floors else _anchored(words, len(kinds))
    out = []
    fixes = _fixes(year, volume, page)
    for n, row in enumerate(cells):
        joined = []
        for kind, ws in zip(kinds, row):
            lines, last = [], None
            for y, x, text in sorted(ws):
                if last is None or y - last > 14:
                    lines.append([])
                lines[-1].append((x, text))
                last = y
            value = " ".join(t for line in lines for _x, t in sorted(line))
            if kind in ("amount", "number"):
                value = value.replace(" ", "")
                if rules.on("ocr_euro_sign"):
                    value = value.replace("€", " €").strip()
            key = (n + 1, len(joined), value)
            if key not in fixes and kind == "amount" and rules.on("ocr_euro_sign"):
                # The euro sign read as another mark (`0,00#`, a `4`).
                value = re.sub(r"^(-?\d[\d.]*,\d\d)\s?(?:[^\d\s€]{1,3}|4)$", r"\1 €", value)
            if key not in fixes and rules.on("ocr_faint_rules"):
                value = _unspeckled(kind, value)
            joined.append(fixes.get(key, value))
        out.append(joined)
    return out


def _unspeckled(kind, value):
    """A pale scan's specks: marks around a number or a code, and an amount's
    separators read as another mark. Amounts there print as `1.234,56 €`."""
    if kind in ("amount", "rowsum", "years"):
        found = re.fullmatch(r"\D*(\d[\d.,-]*?)[.,](\d\d)\D*", value)
        if found:
            return re.sub(r"\D", ".", found[1]) + f",{found[2]} €"
        return value
    if kind in ("number", "code"):
        return re.sub(r"^[^\w]+|[^\w]+$", "", value)
    return value


def _anchored(words, columns):
    anchors = []
    for _c, y, _x, _t in sorted((w for w in words if w[0] == columns - 2), key=lambda w: w[1]):
        if not anchors or y - anchors[-1] > 20:
            anchors.append(y)
    pitch = sorted(b - a for a, b in zip(anchors, anchors[1:]))[len(anchors) // 2 - 1]
    cells = [[[] for _ in range(columns)] for _ in anchors]
    for col, y, x, text in words:
        i = max((i for i, at in enumerate(anchors) if y >= at - 0.4 * pitch), default=0)
        cells[i][col].append((y, x, text))
    return cells


def _between(floors, words, kinds):
    """The records of a grid page: the words between two rules, where the first
    column opens on a number (a heading or a total does not). A table of text
    (Difesa 4) also keeps a record whose number was misread, and the cells atop
    a page that go on from the page before (their first column empty)."""
    columns, text_table = len(kinds), "amount" not in kinds
    cells = [[[] for _ in range(columns)] for _ in floors[1:]]
    for col, y, x, text in words:
        i = next((i for i, (a, b) in enumerate(zip(floors, floors[1:])) if a <= y < b), None)
        if i is not None:
            cells[i][col].append((y, x, text))
    out = []
    for row in (r for r in cells if any(r)):
        if row[0] and re.match(r"\d+$", min(row[0])[2].strip("|.")):
            out.append(row)
        elif text_table:
            if not out and not row[0] or out and row[0]:
                out.append(row)
        # Its number misread: a record still, when most other cells hold amounts.
        # 3A has two amount columns in eight: count those alone.
        elif rules.on("ocr_faint_rules") and row[0] and all(
                any(re.search(r"\d,\d\d", t) for *_, t in c)
                for c, kind in zip(row, kinds) if kind == "amount"):
            out.append(row)
        # (a pale sheet's totals box has no number at all, and is no record)
        elif (row[0] or not rules.on("ocr_faint_rules")) and 2 * sum(
                any(re.search(r"\d,\d\d", t) for *_, t in c) for c in row[1:]) > columns:
            out.append(row)
    return out


def _fixes(year, volume, page):
    """`ocr-fixes.tsv`: what OCR misread, seen on the page's image."""
    with open(DATA / "ocr-fixes.tsv", encoding="utf-8") as fh:
        lines = [ln for ln in fh if not ln.startswith("#")]
    return {(int(r["row"]), int(r["column"]), r["ocr"]): r["printed"]
            for r in csv.DictReader(lines, delimiter="\t", quoting=csv.QUOTE_NONE)
            if (r["year"], r["volume"], r["page"]) == (str(year), Path(volume).stem, str(page))}


def main(year, volume, *pages):
    read = {"--grid": read_grid, "--text": read_text}
    how = next((read[p] for p in pages if p in read), read_page)
    pages = [p for p in pages if p not in read]
    rules.use(year)
    version = subprocess.run(["tesseract", "--version"], capture_output=True, text=True,
                             check=True).stdout.split()[1]
    where = Path("Out", "ocr", year, f"tess{version}-{LANG}-psm{PSM}-{DPI}dpi")
    where.mkdir(parents=True, exist_ok=True)
    for page in pages:
        words = how(Path("In", year, volume), int(page))
        target = where / f"{Path(volume).stem}.p{page}.tsv"
        part = target.with_suffix(".part")
        part.write_text("column\ty\tx\ttext\n" + "".join(f"{c}\t{y}\t{x}\t{t}\n"
                                                         for c, y, x, t in words), "utf-8")
        os.replace(part, target)
        print(target, len(words), "words")


if __name__ == "__main__":
    main(*sys.argv[1:])
