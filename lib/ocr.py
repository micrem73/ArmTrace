"""Scanned table pages (no text layer), read by OCR (maintainer, 2026-12-31).

`python3 -m lib.ocr 2024 <volume.pdf> <pdf page>...` reads each page: turned
upright, cut into columns at its drawn vertical rules, each column's body read
by tesseract on its own. The words are kept in git under `Out/ocr/`, and the
extraction reads them from there: tesseract runs once per page.
"""
import csv
import io
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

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


def read_page(pdf, page):
    """[(column, y, x, text)] of the table's body on one scanned page."""
    from PIL import Image
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["pdftoppm", "-r", str(DPI), "-f", str(page), "-l", str(page), "-gray",
                        "-png", "-singlefile", str(pdf), f"{tmp}/p"], check=True)
        image = Image.open(f"{tmp}/p.png").convert("L")
        turn = re.search(r"Rotate: (\d+)", _tesseract(image, "--psm", "0", "-l", "osd"))
        if turn and int(turn.group(1)):
            image = image.rotate(-int(turn.group(1)), expand=True)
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
    if 1 + max(w[0] for w in words) != len(kinds):
        raise ValueError(f"{file}: {1 + max(w[0] for w in words)} columns, {len(kinds)} agreed")
    anchors = []
    for _c, y, _x, _t in sorted((w for w in words if w[0] == len(kinds) - 2), key=lambda w: w[1]):
        if not anchors or y - anchors[-1] > 20:
            anchors.append(y)
    pitch = sorted(b - a for a, b in zip(anchors, anchors[1:]))[len(anchors) // 2 - 1]
    cells = [[[] for _ in kinds] for _ in anchors]
    for col, y, x, text in words:
        i = max((i for i, at in enumerate(anchors) if y >= at - 0.4 * pitch), default=0)
        cells[i][col].append((y, x, text))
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
            joined.append(fixes.get((n + 1, len(joined), value), value))
        out.append(joined)
    return out


def _fixes(year, volume, page):
    """`ocr-fixes.tsv`: what OCR misread, seen on the page's image."""
    with open(DATA / "ocr-fixes.tsv", encoding="utf-8") as fh:
        lines = [ln for ln in fh if not ln.startswith("#")]
    return {(int(r["row"]), int(r["column"]), r["ocr"]): r["printed"]
            for r in csv.DictReader(lines, delimiter="\t", quoting=csv.QUOTE_NONE)
            if (r["year"], r["volume"], r["page"]) == (str(year), Path(volume).stem, str(page))}


def main(year, volume, *pages):
    version = subprocess.run(["tesseract", "--version"], capture_output=True, text=True,
                             check=True).stdout.split()[1]
    where = Path("Out", "ocr", year, f"tess{version}-{LANG}-psm{PSM}-{DPI}dpi")
    where.mkdir(parents=True, exist_ok=True)
    for page in pages:
        words = read_page(Path("In", year, volume), int(page))
        target = where / f"{Path(volume).stem}.p{page}.tsv"
        part = target.with_suffix(".part")
        part.write_text("column\ty\tx\ttext\n" + "".join(f"{c}\t{y}\t{x}\t{t}\n"
                                                         for c, y, x, t in words), "utf-8")
        os.replace(part, target)
        print(target, len(words), "words")


if __name__ == "__main__":
    main(*sys.argv[1:])
