"""One table's rows, read in the source volumes, as printed.

The SQL side of the pipeline (DECISIONS.md 2026-10-19): a table is read page
by page through `lib/source` (clipped, glyphs decoded), its columns are the
ones agreed in `lib/data/columns.tsv`, and every row keeps the printed text
beside the parsed value. Nothing is filled in, corrected or guessed: a cell
the archive leaves blank stays blank, a value that does not parse is NULL with
its printed text kept and an issue recorded.

Each page is one of four kinds:

  header        it prints the column header in a grid (`geometry.grid_header`);
                the header's labels must match the agreed ones, or the table
                is refused -- a renamed column is a decision, not a guess
  continuation  no header, but its column walls stand where the header's do
                (2025 EE p2, Difesa 4 p2): the columns carry over
  summary       neither: the table's own printed summary (MAE A1's last page,
                `Totale Valore in EURO : 7.721.114.868,99`), kept as label and
                value pairs in `totals`, the extraction's oracle
  illegible     no text to read

The body of a page is what lies inside the table's grid; it is cut into
records by one rule, measured on the five pilot tables:

  * within a box between two horizontal rules, if at most one printed line
    carries a value, the box is one record and its lines are joined: a cell
    that wraps (T2 `Valore autorizzazioni / individuali esportazione (Mrd €)`,
    Difesa 4's company lists, 2024 EE's `Causale`) is one cell;
  * otherwise each printed line is a record, and a line that carries no value
    either heads a group (MAE A1's operator, one run of text across the row)
    or continues the record above it (A1's wrapped `Materiale` description).
    A page that opens with such a line continues the previous page's record.

Row kinds: `total` (a `Totale` label), `subtotal` (amounts only, in a table
with groups), `group`, `data`.
"""
import csv
import functools
import importlib
import itertools
import re
from dataclasses import dataclass, field
from pathlib import Path

from lib import geometry as geo
from lib import grammar as gra
from lib import glyphs, ocr, rules, source

DATA = Path(__file__).parent / "data"
TOL = geo.RULE_TOL

# A value-shaped cell: what tells a record's line from a wrapped text line.
VALUE_SHAPES = {gra.SHAPE_NUMBER, gra.SHAPE_CURRENCY, gra.SHAPE_DATE,
                gra.SHAPE_PERCENT, gra.SHAPE_CODE, gra.SHAPE_YEAR}
# Columns of printed words: a value's shape there is text (`CAL. 5,56`).
TEXT_TYPES = {"text", "group", "carry", "block"}
# A printed amount: what must never be lost outside a table's body.
AMOUNT_WORD = re.compile(r"\d,\d{2}%?$")
SUMMARY_AMOUNT = re.compile(r"\d\.\d{3},\d$|\d,\d{2}%?$")
# A note printed under the table belongs to it (DECISIONS.md 2026-10-17).
# Difesa 4 p256 marks its footnote with a bare superscript, `1   Leonardo SpA ...`.
# MAE A2 prints the cooperation share under its totals, `(pari a 3,43 %)`.
# Under a summary box (2024 MAE F2 p924, inside the floor that closes it).
NULL_VALUES = re.compile(r"LE AUTORIZZAZIONI CON VALORE NULLO")
NOTE_START = re.compile(r"^\s*(?:\(\s*pari\s+a\b|\(\s*\*+\s*\)|\*+|\(\d+\)|\d{1,2}\s{2,}\S|Fonte\b|Legenda\b|Note?\b|N\.\s*B\.)",
                        re.IGNORECASE)
# The page stamp a table prints in its own direction, outside its grid: MAE
# `MAECI - UAMA - CENTRO INFORMATICO  Pagina 80 di 537  TAB A1`, Dogane
# `Pag. 9 di 9`. Not table content, never lost text.
STAMP = re.compile(r"Pag(?:ina|\.)?\s*\d+\s*di\s*\d+|CENTRO\s+INFORMATICO|^TAB\.?\s*\S+$",
                   re.IGNORECASE)
# The Parliament's running head, in the table's direction on a page that does
# not rotate it (Difesa 4: `Camera dei Deputati … – 1292 – Senato della Repubblica`).
FURNITURE = re.compile(r"Camera\s+dei\s+Deputati|Senato\s+della\s+Repubblica|LEGISLATURA|"
                       r"DISEGNI\s+DI\s+LEGGE|DOCUMENTI|^\W*\d{1,4}\W*$")
RUNNING_HEAD = re.compile(r"Camera\s+dei\s+Deputati|Senato\s+della\s+Repubblica|LEGISLATURA\s+[—–-]")
PAGE_NUMBER = re.compile(r"\d{1,4}(?:\s*/\s*\d{1,4})?")
PAGE_NUMBER_GAP = 20            # points under the lowest floor
YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
PERIOD = re.compile(r"((?:19|20)\d{2})\s*-\s*((?:19|20)\d{2})")
# A line naming a block's year alone (T21 `Anno 2022` over each year's block).
YEAR_HEADING = re.compile(r"(?:Anno\s+)?((?:19|20)\d{2})", re.IGNORECASE)
FOOTNOTE = re.compile(r"^\(\s*\*+\s*\)")
# An operator or licence with no movement in the year (MAE N1, O1, P1, P2).
NO_MOVEMENT = re.compile(r"(?:nessuna|senza)\s+movimentazion[ei]\s+di\s+materiale"
                         r"(?:\s+nel\s+periodo\s+di\s+riferimento)?", re.IGNORECASE)
TOTAL_LEAD = re.compile(r"^total[ei]\b", re.IGNORECASE)
# A subtotal named after its group: MEF II `A.L.A.  S.p.A. Totale  € 1.000.722,54`.
SUBTOTAL_TAIL = re.compile(r"^(\S.*?)\s+totale$", re.IGNORECASE)


# --------------------------------------------------------------------------
# the agreed columns
# --------------------------------------------------------------------------


@dataclass
class Column:
    key: str
    type: str
    labels: list
    sum: bool = False
    else_col: str = None        # `sum else <col>@<col2>=<value>`
    else_when: tuple = None
    unless: str = None          # `unless <col>`: a row with <col> printed adds nothing
    link: tuple = None          # `link`: (amount col, item col, opener col)
    of: str = None              # `company`, `country`: the column printing the name
    from_unit: str = None       # `country`: the unit column whose opener's nation a blank takes
    event: str = None           # `event <WORD>`: filled on the list headed <WORD>
    against: dict = None        # `block`: {block: the row it adds up to, not the total}
    once: bool = False          # `once`: stored on the edition year's row only (3B)
    span: int = None            # `periods`: a column's years past its first (T3: 4)
    scales: str = None          # `scale <col>`: the unit printed after <col>'s value (T6)
    rank: bool = False          # `rank`: a position printed in brackets, `(76)` (T6)
    prints_text: bool = False   # `text`: a year column printing text (T14.1's operator)
    under: str = None           # `under <col>`: printed under <col>'s value, its cell (T1)
    colour: dict = None         # `colour`: {legend label: column or number}, from fills (T15)

    def sum_sql(self):
        """The SQL a data row adds to this column's printed totals, or None.

        Stored in `column_def.sum_sql`, so a query adds a column up the way
        the table does: `SELECT total(<sum_sql>) FROM <table>` (facts only:
        no subtotal or total row to leave out). The same rule as `_effective`,
        which the checks use; a test holds the two together. `unless` names a valued column, one
        with its printed text in `<col>_raw`."""
        if not self.sum:
            return None
        expr = self.key
        if self.else_col:
            when_col, when_value = self.else_when
            expr = (f"COALESCE({self.key}, CASE WHEN {when_col} = '{when_value}' "
                    f"THEN {self.else_col} END, 0)")
        if self.unless:
            expr = f"CASE WHEN {self.unless}_raw IS NOT NULL THEN 0 ELSE {expr} END"
        return expr


@dataclass
class Spec:
    table: str
    columns: list
    totals: list = field(default_factory=list)   # (regex, expr)

    @property
    def printed(self):
        """The columns the header prints, in order (not the group heading)."""
        # A group heading in a column the header names (MAE B4's `Area Geografica`)
        # is printed; one over the rows with no column (A1's operator) is not.
        return [c for c in self.columns if c.type not in ("link", "unit", "company", "companies",
                                                           "country", "countries", "bank", "cab")
                and not (c.type == "group" and not any(c.labels)) and not c.colour]

    @property
    def group(self):
        return next((c for c in self.columns if c.type == "group"), None)

    @property
    def link(self):
        return next((c for c in self.columns if c.type == "link"), None)

    @property
    def unit(self):
        return next((c for c in self.columns if c.type == "unit"), None)

    @property
    def units(self):
        return [c for c in self.columns if c.type == "unit"]

    @property
    def company(self):
        return next((c for c in self.columns if c.type == "company"), None)

    @property
    def company_lists(self):
        return [c for c in self.columns if c.type == "companies"]

    @property
    def country(self):
        return next((c for c in self.columns if c.type == "country"), None)

    @property
    def country_lists(self):
        return [c for c in self.columns if c.type == "countries"]

    @property
    def colours(self):
        """The columns read from the cells' fill (T15's `scadute`)."""
        return [c for c in self.columns if c.colour]

    @property
    def years(self):
        return next((c for c in self.columns if c.type == "years"), None)

    @property
    def printed_view(self):
        """Whether `lib/views` rebuilds this table as printed. Plain year
        columns it does (T10: `Anno 2022 / N.`), and one measure under bare
        years (T2); periods, scale and rank, stacked values, several measures
        under bare years (T4), transposed years and year-wise
        text it does not: those tables show their rows only (maintainer,
        2026-10-31)."""
        # Several measures under bare year headings (T4: counts, values, shares):
        # one measure under them (T2, T5, T7, T15) the rebuild draws.
        under_years = [c for c in self.printed if c.type == "years" and not c.colour
                       and any(YEAR_TOKEN.search(x) for x in c.labels)]
        return len(under_years) < 2 and not any(
            c.span is not None or c.scales or c.rank or c.prints_text or c.under
            or c.type == "anno" for c in self.printed)


# A year relative to the edition in an agreed label: `Y`, `Y-4` (T4, T6, T9).
YEAR_TOKEN = re.compile(r"\bY(?:-(\d+))?\b")


def year_label(label, year):
    """An agreed label with its years named: `Anno Y-4` -> `Anno 2021`."""
    return YEAR_TOKEN.sub(lambda m: str(int(year) - int(m.group(1) or 0)), label)


def known_status(key, check, printed):
    """The status the maintainer gave a printed figure that does not add up
    (`known.tsv`: ROUNDING, the source's rounding; PRINT, an error in the
    print), or None. Keyed on the printed figure too: a different figure is
    not the one judged."""
    return _known().get((key, check, printed))


@functools.lru_cache(maxsize=None)
def _known():
    return {(r["table"], r["check"], r["printed"]): r["status"] for r in _rows("known.tsv")}


def _rows(name):
    with open(DATA / name, encoding="utf-8") as fh:
        lines = [ln for ln in fh if not ln.startswith("#")]
    return list(csv.DictReader(lines, delimiter="\t"))


def not_imported():
    """The tables the maintainer chose not to import: one `none` line each in
    columns.tsv (charts, 2026-10-25). No spec: nothing extracts them."""
    return {row["table"] for row in _rows("columns.tsv") if row["type"] == "none"}


def specs(year=None):
    """The agreed columns and totals; with `year`, plus the header variants
    and total lines only that edition prints (`editions/y<year>.py`,
    `COLUMN_LABELS` and `TOTALS`)."""
    out = {}
    for row in _rows("columns.tsv"):
        if row["type"] == "none":
            continue
        col = Column(row["col"], row["type"],
                     [x for x in (row["labels"] or "").split("|")])
        if col.type == "periods":
            # Year columns, each a span of years (T3 `Y-19-Y-15`): read as
            # `years` by its first year, `span` the years after it.
            first, last = (int(x) for x in re.findall(r"Y-(\d+)", col.labels[0]))
            col.type, col.span = "years", first - last
        if (row["sum"] or "").startswith("colour "):
            col.colour = dict(x.strip().split("=") for x in row["sum"][7:].split(";"))
            out.setdefault(row["table"], Spec(row["table"], [])).columns.append(col)
            continue
        rule = (row["sum"] or "").split()
        col.once = "once" in rule
        rule = [w for w in rule if w != "once"]
        if "under" in rule:
            at = rule.index("under")
            col.under, rule = rule[at + 1], rule[:at] + rule[at + 2:]
        if col.type == "link":
            col.link = tuple(rule)
        elif col.type in ("company", "companies", "countries", "rowsum", "bank", "cab") or (
                col.type == "unit" and rule):
            col.of = rule[0]
        elif col.type == "country":
            col.of, col.from_unit = rule[0], (rule[1] if len(rule) > 1 else None)
        elif rule[:1] == ["event"]:
            col.event = rule[1]
        elif rule[:1] == ["scale"]:
            col.scales = rule[1]
        elif rule == ["rank"]:
            col.rank = True
        elif rule == ["text"]:
            col.prints_text = True
        elif col.type == "block" and row["sum"]:
            col.against = dict(x.strip().split("=") for x in row["sum"].split(";"))
        elif rule[:1] == ["sum"]:
            col.sum = True
            if rule[1:2] == ["else"]:
                target, cond = rule[2].split("@")
                col.else_col = target
                col.else_when = tuple(cond.split("="))
            if "unless" in rule:
                col.unless = rule[rule.index("unless") + 1]
        out.setdefault(row["table"], Spec(row["table"], [])).columns.append(col)
    for spec in out.values():
        valued = {c.key for c in spec.columns if c.type in ("amount", "number", "date")}
        for col in spec.columns:
            if col.unless and col.unless not in valued:
                raise ValueError(f"{spec.table}.{col.key}: `unless {col.unless}` "
                                 "must name an amount, number or date column")
    for row in _rows("totals.tsv"):
        out[row["table"]].totals.append((re.compile(row["label"]), row["expr"]))
    if year:
        _edition_specs(out, year)
    return out


def _edition(year, name, default):
    """The edition's `name`, or `default` (also for a year with no edition)."""
    try:
        edition = importlib.import_module(f"editions.y{year}")
    except ModuleNotFoundError as exc:
        if exc.name != f"editions.y{year}":
            raise
        return default
    return getattr(edition, name, default)


def _edition_specs(out, year):
    try:
        edition = importlib.import_module(f"editions.y{year}")
    except ModuleNotFoundError as exc:
        if exc.name != f"editions.y{year}":
            raise
        return
    for table, extra in getattr(edition, "EXTRA_COLUMNS", {}).items():
        columns = out[table].columns
        for key, col_type, label, after, of in extra:
            col = Column(key, col_type, [label])
            if of:
                col.of, col.from_unit = of, None
            at = next((i + 1 for i, c in enumerate(columns) if c.key == after), len(columns))
            columns.insert(at, col)
    for (table, key), labels in getattr(edition, "COLUMN_LABELS", {}).items():
        col = next(c for c in out[table].columns if c.key == key)
        col.labels = [x for x in col.labels if x] + labels.split("|")
    for (table, key), against in getattr(edition, "COLUMN_AGAINST", {}).items():
        next(c for c in out[table].columns if c.key == key).against = against
    for table, label, expr in getattr(edition, "TOTALS", ()):
        out[table].totals.append((re.compile(label), expr))


def same_name(a, b):
    """Two printings of one group's name: spaces apart only (2023 MEF BB1)."""
    if not rules.on("group_name_spaces"):
        return a == b
    return "".join((a or "").split()) == "".join((b or "").split())


def sql_name(key):
    """`DOG/A1C2/M1` -> `dog_a1c2_m1`."""
    return re.sub(r"[^a-z0-9]+", "_", key.lower()).strip("_")


def fold(label, year):
    """A printed label in comparable form, years relative to the edition."""
    def rel(m):
        k = int(year) - int(m.group())
        return "y" if k == 0 else f"y{-k:+d}"
    def rel2(m):                # a date's two-digit year (Difesa 3A `01/01/25`, T1 `2025/24`)
        k = int(year) % 100 - int(m.group())
        return "y" if k == 0 else f"y{-k:+d}"
    text = gra.normalise_text(label).replace("’", "'").lower()
    text = re.sub(r"(?<=[\dy]/)\d{2}\b", rel2, YEAR.sub(rel, text))
    # Spaces do not tell labels apart: T88 p2 breaks `autorizzazion i`.
    return re.sub(r"\s+", "", text)


# --------------------------------------------------------------------------
# reading
# --------------------------------------------------------------------------


@dataclass
class Result:
    key: str
    rows: list = field(default_factory=list)      # dicts, see Reader.emit
    totals: list = field(default_factory=list)    # (pdf_page, printed_page, label, raw)
    notes: list = field(default_factory=list)     # (pdf_page, printed_page, text)
    caption: list = field(default_factory=list)   # printed lines above the first header
    issues: list = field(default_factory=list)    # (pdf_page, kind, detail)
    labels: list = field(default_factory=list)    # printed header, first page
    columns: list = field(default_factory=list)   # the spec column under each label
    pages: dict = field(default_factory=dict)     # kind -> count


def page_words(page, frame=None):
    """Decoded words in reading space, the furniture's direction left out.

    `frame` is the table's, once known: a page that holds only a header and
    one operator name (MAE A1 p147) has fewer rotated characters than its
    upright running head, and read in the page's own dominant direction the
    table comes out letter by letter."""
    # The Parliament's running head does not vote: on a page holding a few
    # rotated rows (DOG A1C89 O) it outnumbers them.
    frame = frame or geo.Frame(geo.dominant_direction(page, exclude=FURNITURE.search)["right"])
    foreign = [d for d in ((1, 0), (0, 1), (-1, 0), (0, -1))
               if d != (round(frame.right[0]), round(frame.right[1]))]
    words = [w for w in geo.lines_of(page, frame, foreign_dirs=foreign) if not w.foreign]
    # A word printed twice over itself is printed once (MAE N1 p182, a line
    # 0.1 pt from its copy): two values never share a place.
    seen, once = set(), []
    for w in words:
        u, v = round(w.u0), round(w.v0)
        if not any((w.text, u + du, v + dv) in seen for du in (-1, 0, 1) for dv in (-1, 0, 1)):
            seen.add((w.text, u, v))
            once.append(w)
    # One word written in two pieces that touch, no space at the seam (2023
    # T141 `MBDA ITAL` + `IA S.p.A.`): one word.
    if rules.on("join_split_words"):
        once.sort(key=lambda w: (round(w.v0), w.u0))
    joined = []
    for w in once if rules.on("join_split_words") else ():
        head = joined[-1] if joined else None
        if rules.on("join_past_blanks") and w.text.strip():
            # Blank words lie between the two halves (2022 `Fini Do` + `ganali`).
            head = next((h for h in reversed(joined) if h.text.strip()), None)
        past = rules.on("join_past_blanks")
        if (head and abs(w.v0 - head.v0) < 0.2
                and (-0.6 < w.u0 - head.u1 < 0.5 if past else abs(w.u0 - head.u1) < 0.2)
                and ((head.text[-1:].isalpha() or head.text[-1:] == ".") and w.text[:1].isalpha()
                     # A figure in two spans too (2022 `1` `3,23`, `0` `,18`).
                     or past and head.text[-1:].isdigit() and re.match(r"[\d,]", w.text))):
            head.text, head.u1 = head.text + w.text, w.u1
        else:
            joined.append(w)
    if rules.on("join_split_words"):
        once = joined
    # Full stops written apart but touching the word they end are its own
    # (2023 MAE T142 `AVIO S.p.A` + `..`).
    for stop in [w for w in once if rules.on("loose_full_stops")
                 and w.text.strip() and not w.text.strip(" .")]:
        head = next((w for w in once if w is not stop and abs(w.v0 - stop.v0) < 1
                     and abs(stop.u0 - w.u1) < 0.3 and not w.text[-1:].isspace()), None)
        if head:
            head.text, head.u1 = head.text + stop.text.strip(), stop.u1
            once.remove(stop)
    return frame, once


def centred_blocks(box, lines, valued, pitch):
    """The first record of each block, when no rule parts the blocks and each
    label stands in the middle of its own (MAE P2 2022 `EXP def` beside the
    seventh country's rows). None where the labels do not account for every
    record of the box."""
    def mid(k):
        return (min(w.v0 for w in box[k]) + max(w.v1 for w in box[k])) / 2

    start, firsts = 0, []
    for k in lines:
        if start == len(valued):
            return None
        end = 2 * mid(k) - mid(valued[start]) + pitch / 2
        stop = start
        while stop < len(valued) and mid(valued[stop]) <= end:
            stop += 1
        if stop == start:
            return None
        firsts.append(valued[start])
        start = stop
    return firsts if start == len(valued) else None


def is_note(text):
    """A footnote: one opening as notes do (`(*)`, `Fonte`, ...), or a sentence
    of its own, eight words or more ending a sentence (MAE D, G1, G2, I:
    `LE AUTORIZZAZIONI CON VALORE NULLO SONO CONTABILIZZATE AI SOLI FINI
    DOGANALI (SENZA REGOLAMENTO FINANZIARIO).`)."""
    if rules.on("company_heading_is_no_note") and text.endswith("& C."):
        return False                # a partnership's name, however long
    text = text.strip()
    last = text.split()[-1] if text else ""
    # A sentence's end, not an abbreviation's: A1's operator `... AMEDEO LIA S.P.A.`.
    sentence = text.endswith(".") and "." not in last[:-1]
    return bool(NOTE_START.match(text)) or (len(text.split()) >= 8 and sentence)


def _rotated_cells(page, frame, levels):
    """[(u, v_top, v_bottom, text)]: text printed across the table's lines
    (T13's `Categoria (Military List)`, rotated in its stub), with the floors
    above and below it that cross its column: the cell it labels."""
    out = []
    for span in page.get_texttrace(across=True):
        text = " ".join("".join(chr(c[0]) for c in span["chars"]).split())
        x0, y0, x1, y1 = span["bbox"]
        us, vs = zip(*(frame.point(x, y) for x, y in ((x0, y0), (x1, y1))))
        u = sum(us) / 2
        crossing = [lv[0] for lv in levels if lv[1] - TOL <= u <= lv[2] + TOL]
        above = [v for v in crossing if v <= min(vs)]
        below = [v for v in crossing if v >= max(vs)]
        if text and above and below:
            out.append((u, max(above), min(below), text))
    return out


def _rules(page, frame, pieces=False):
    """(walls, levels), and the floor pieces as drawn when `pieces`: a level
    joins every piece at its height, over gaps (N1 rules each movement right
    of the operator's column, the level runs across it)."""
    segs = geo.rule_segments(page, frame, min_len=geo.WALL_MIN_LEN)
    rules = geo._join_walls(segs["walls"], TOL), geo.join_floors(segs["floors"], TOL)
    return rules + (segs["floors"],) if pieces else rules


def _wall_lengths(walls, v_top):
    """(bottom, length under `v_top`) of each wall. A grid may draw one wall a
    block or a row at a time (2024 MAE T12): the pieces at one place are one
    wall, as long as they cover."""
    out = []                            # [u, lowest point so far, covered]
    for u, a, b in sorted(walls, key=lambda w: (round(w[0]), w[1])):
        a = max(a, v_top)
        if out and abs(out[-1][0] - u) <= TOL:
            out[-1][2] += max(0, b - max(a, out[-1][1]))
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([u, b, b - a])
    return [(b, length) for _u, b, length in out]


def _page_number(words, levels):
    """The page's own number: the last line of the page, a bare integer well
    under every floor of the grid (2024 MAE T17 `45`, printed in the middle of
    the foot). Read as a line it is a data row, and it stretches the table's
    bottom over the prose between them (T12, T22)."""
    # Floors only: on a landscape page a rule of the page reads as a wall.
    bottom = max([v for v, _a, _b in levels], default=None)
    inked = [w for w in words if w.text.strip()]
    if bottom is None or not inked:
        return []
    last = geo.row_bands(inked)[-1]
    text = " ".join(w.text.strip() for w in sorted(last, key=lambda w: w.u0))
    if (PAGE_NUMBER.fullmatch(text)
            and min(w.v0 for w in last) > bottom + PAGE_NUMBER_GAP):
        return last
    return []


def _shifted_columns(cells, walls):
    """The header's columns moved to where this page draws them: the one offset
    putting a wall on the most column edges, on at least half of them."""
    edges = [c["u0"] for c in cells] + [cells[-1]["u1"]]
    positions = sorted({round(u, 1) for u, _a, _b in walls})

    def score(d):
        return sum(any(abs(e + d - x) <= TOL for x in positions) for e in edges)

    offsets = [x - e for x in positions for e in edges if abs(x - e) <= 20]
    best = max(offsets, key=lambda d: (score(d), -abs(d)), default=None)
    if best is None or score(best) < 0.5 * len(edges):
        return None
    return [{**c, "u0": c["u0"] + best, "u1": c["u1"] + best} for c in cells]


def _join_stubs(words, walls, levels):
    """A row label wrapped over its cell's lines, as one word at their middle,
    where the row's counts stand (2022 MAE T4 `100 -1000` / `mln`). The cell is
    between two floors that reach the grid's left edge, left of the next wall."""
    edges = geo._merge_positions([u for u, _a, _b in walls], TOL)
    if len(edges) < 2:
        return words
    floors = sorted(v for v, a, _b in levels if a <= edges[0] + TOL)
    for top, bottom in zip(floors, floors[1:]):
        stub = sorted((w for w in words if w.text.strip() and top < w.vmid < bottom
                       and edges[0] - TOL <= w.umid <= edges[1]), key=lambda w: (w.v0, w.u0))
        if len({round(w.v0) for w in stub}) < 2:
            continue
        v = (stub[0].v0 + stub[-1].v0) / 2
        first = stub[0]
        one = geo.Word(" ".join(w.text.strip() for w in stub),
                       min(w.u0 for w in stub), max(w.u1 for w in stub),
                       v, v + first.v1 - first.v0, first.size, first.bold, first.font)
        words = [w for w in words if w not in stub] + [one]
    return words


def _page_columns(cells, walls):
    """The header's columns as this page draws them, or None.

    A continuation page prints the same grid as the header page, but not in
    the same place: 2025 EE p2 stands 10.9 pt right of p1 (odd and even pages
    have different margins), so first every column edge must find a wall at
    one common offset. Failing that, the page may redraw the grid with other
    widths (Difesa 4 p255, EE's last page): the columns are then its own long
    walls, taken in order, when there are exactly as many as the header has
    edges; or all its walls, when merged cells break the inner ones into short
    pieces (MEF II's last page, p427). Anything else is not this table's grid.
    """
    edges = [c["u0"] for c in cells] + [cells[-1]["u1"]]
    positions = sorted({round(u, 1) for u, _a, _b in walls})
    for u in positions:
        d = u - edges[0]
        if all(any(abs(e + d - x) <= TOL for x in positions) for e in edges):
            return [{**c, "u0": c["u0"] + d, "u1": c["u1"] + d} for c in cells]
    longest = max((b - a for _u, a, b in walls), default=0)
    long_walls = geo._merge_positions(
        [u for u, a, b in walls if b - a >= 0.5 * longest], TOL)
    for found in (long_walls, geo._merge_positions([u for u, _a, _b in walls], TOL)):
        if len(found) == len(edges):
            return [{**c, "u0": a, "u1": b}
                    for c, a, b in zip(cells, found, found[1:])]
    return None


# The unprinted space between two blocks of year columns (T20's 2025 and 2024):
# a column of the page, not of the table; a value printed in it is an issue.
GAP = Column("", "gap", [""])


SHORT_DATE = re.compile(r"\d{2}/\d{2}/\d{4}")


def give_back(bands):
    """A figure banded with a name's cut second line above its own row (2024
    MAE A3 p574: `S.P.A.`, only its glyph tops printed, 4 points over
    AEREA's row): it is level with the row below, which lacks it."""
    bands = [list(b) for b in bands]
    for a, b in zip(bands, bands[1:]):
        top, below = min(w.v0 for w in a), min(w.v0 for w in b)
        left = min(w.u0 for w in a + b)
        for w in [w for w in a if w.v0 - top > 2 and below - w.v0 <= 1.5 and w.u0 > left + 50]:
            if (all(x.u0 <= left + 1 for x in a if x is not w)
                    and not any(x.u0 < w.u1 and w.u0 < x.u1 for x in b)):
                a.remove(w)
                b.append(w)
    # A tall row's date set above its line (2024 Difesa 3A p56 `22/04/2024`).
    out = []
    for b in bands:
        a = out[-1] if out else []
        if (len(a) == 1 and len(b) >= 3 and SHORT_DATE.fullmatch(a[0].text.strip())
                and 0 < min(w.v0 for w in b) - a[0].v0 <= 6
                and not any(x.u0 < a[0].u1 and a[0].u0 < x.u1 for x in b)):
            b.append(out.pop()[0])
        out.append(b)
    return out


class Reader:
    def __init__(self, year, key, spec):
        self.year, self.key, self.spec = str(year), key, spec
        self.result = Result(key)
        self.cells = None           # the header's columns, reading space
        self.order = None           # header column index -> spec column
        self.year_of = {}           # header column index -> printed year (T2)
        self.group = None           # the current group heading
        self.carried = {}           # column index -> text carried down (`carry`)
        self.frame = None           # the table's reading frame, from its header
        self.row_ord = 0
        self.blocks = []            # labels of cells spanning rows (`block`)

    # -- header ---------------------------------------------------------------

    def accept_header(self, cells, pdf_page):
        printed = self.spec.printed
        if not self.spec.years and len(cells) > len(printed):
            # The gap between two header boxes is no column (MAE T17): an
            # empty cell is dropped when the rest are as many as agreed.
            kept = [c for c in cells if c["text"].strip() or c.get("over", "").strip()]
            if len(kept) == len(printed):
                cells = kept
        if not self.spec.years and len(cells) + 1 == len(printed):
            # One cell holding two agreed labels stacked (MAE N1 `Licenza Data
            # Aut.`: the licence over its date): two columns, the second of no
            # width; `place` gives it the cell's date.
            for k, c in enumerate(cells):
                if k + 1 < len(printed) and fold(c["text"], self.year) in [
                        fold(f"{a} {b}", self.year) for a in printed[k].labels
                        for b in printed[k + 1].labels]:
                    a, b = printed[k].labels[0], printed[k + 1].labels[0]
                    cells = cells[:k] + [{**c, "text": a}, {**c, "text": b, "u0": c["u1"]}] \
                        + cells[k + 1:]
                    self.stacked = (k, k + 1)
                    break
        texts = [gra.normalise_text(c["text"]) for c in cells]
        overs = [gra.normalise_text(c.get("over", "")) for c in cells]
        # A two-level label is stored as printed, top first: `Anno 2022 / N.`.
        labels = [" / ".join(x for x in (o, t) if x) for o, t in zip(overs, texts)]
        printed = self.spec.printed
        measures = [c for c in printed if c.type == "years"]
        order, year_of, seen = [], {}, {}
        runs, run_years, last_run = 0, [], {}
        if measures:
            # Fixed columns, in their order, and year columns: a year printed
            # alone (T2: the label is the year, one measure), or over a measure
            # (T10: `Anno 2022` over `N.`), or under one (3B: `INCASSO` over `2022`).
            fixed = [c for c in printed if c.type != "years"]
            for i, (over, text) in enumerate(zip(overs, texts)):
                if fixed and fold(text, self.year) in [
                        fold(x, self.year) for x in fixed[0].labels]:
                    order.append(fixed.pop(0))
                    continue
                if not over and not text and year_of:
                    order.append(GAP)       # between two year blocks (T20): empty
                    continue
                year, measure = None, None
                if over and YEAR.search(over):
                    year, label = YEAR.search(over).group(), text
                elif over and YEAR.fullmatch(text):
                    year, label = text, over
                elif not over and YEAR.fullmatch(text) and len(measures) == 1 \
                        and fold(text, self.year) in [x.lower() for x in measures[0].labels]:
                    year, measure = text, measures[0]
                elif not over and YEAR.fullmatch(text) and len(measures) > 1 \
                        and all(fold(text, self.year) in [x.lower() for x in m.labels]
                                for m in measures):
                    # Bare years for several measures (MAE T4): the k-th run of
                    # years is the k-th measure; a run ends where a year repeats.
                    if run_years and int(text) <= run_years[-1]:
                        runs += 1
                        run_years = []
                    run_years.append(int(text))
                    if runs >= len(measures):
                        return self._refuse(pdf_page, labels)
                    year, measure = text, measures[runs]
                    last_run.setdefault(runs, []).append(i)
                elif not over and PERIOD.fullmatch(text) and len(measures) == 1 \
                        and measures[0].span is not None \
                        and fold(text, self.year) in [fold(x, self.year) for x in measures[0].labels]:
                    year, measure = PERIOD.fullmatch(text).group(1), measures[0]   # T3
                if year and measure is None:
                    # Two measures may share a label printed over both (T81:
                    # `N. autorizzazioni e valore in €` over the count and the
                    # value): the k-th column under it is the k-th measure.
                    same = [m for m in measures if fold(label, self.year) in
                            [fold(x, self.year) for x in m.labels]]
                    seen[(year, label)] = k = seen.get((year, label), -1) + 1
                    measure = same[k] if k < len(same) else None
                if measure is None:
                    return self._refuse(pdf_page, labels)
                order.append(measure)
                year_of[i] = int(year)
            if fixed or not year_of:
                return self._refuse(pdf_page, labels)
            found = [k for k, m in enumerate(measures) if m in order]
            if not last_run and found and all(YEAR_TOKEN.fullmatch(x)
                                              for m in measures[max(found) + 1:] for x in m.labels):
                # The measures labelled over their years (2024 T4 `Paesi
                # destinatari`, `Valore complessivo autorizzazioni`), the
                # percentage still under each value with no label of its own.
                runs = max(found)
                last_run = {runs: [i for i, m in enumerate(order) if m is measures[runs]]}
            if last_run and runs + 1 < len(measures):
                # Measures beyond the runs print under the last run's values, on
                # the line below (T4's % under each value): a column of no width
                # beside each of its cells; `place` fills it.
                extra = measures[runs + 1:]
                stack = {}
                for i in reversed(last_run[runs]):
                    for m in reversed(extra):
                        cells.insert(i + 1, {**cells[i], "text": "", "u0": cells[i]["u1"]})
                        order.insert(i + 1, m)
                        year_of = {(j + 1 if j > i else j): y for j, y in year_of.items()}
                        year_of[i + 1] = year_of[i]
                # Positions after the inserts: each last-run cell, then its stack.
                pos = [j for j, m in enumerate(order) if m is measures[runs]]
                for j in pos:
                    stack[j] = [j + 1 + k for k in range(len(extra))]
                self.stacked_years = stack
                labels = labels + [""] * (len(cells) - len(labels))
        else:
            if len(labels) != len(printed):
                return self._refuse(pdf_page, labels)
            for label, text, col in zip(labels, texts, printed):
                # A two-level label matches by its own (lower) label too (MEF
                # KK1, MAE T17: `Autorizzazioni Generali / AGT 1` is `AGT 1`).
                agreed = [fold(x, self.year) for x in col.labels]
                if fold(label, self.year) not in agreed and fold(text, self.year) not in agreed:
                    return self._refuse(pdf_page, labels)
                order.append(col)
        if self.cells is None:
            # A label the text layer spaces differently (T22 `N umero`) is
            # stored in its agreed spelling: the print does not differ.
            def agreed(lab, col):
                same = [x for x in (col.labels if col is not GAP else [])
                        if "Y" not in x and re.sub(r"\s+", "", x) == re.sub(r"\s+", "", lab)]
                return same[0] if same else lab
            self.result.labels = [agreed(lab, col) for lab, col in zip(labels, order)]
            self.result.columns = order
        self.cells, self.order, self.year_of = cells, order, year_of
        return True

    def summary_page(self, words):
        """A page with no header whose first line printing an amount is one of
        the table's agreed summary lines (`totals.tsv`): its summary (MAE F1's
        last page, boxed: its walls would pass for the grid's). Rows before it
        make it a page of the grid (MAE D's last page: OCEANIA, then the box)."""
        for band in geo.row_bands(words):
            text = gra.normalise_text(" ".join(w.text for w in sorted(band, key=lambda w: w.u0)))
            if any(AMOUNT_WORD.search(w.text.strip()) for w in band):
                return any(rx.search(text) for rx, _expr in self.spec.totals)
        return False

    def split_merged(self, header, words, walls):
        """A header cell holding two agreed labels in a row, with no wall drawn
        between them in the header (MAE F1: `Ammontare EURO`; the wall runs
        only round the body's amounts): two cells, divided where a wall stands
        in the gap between the two labels' words, else midway."""
        if self.spec.years:
            return self.split_years(header, words, walls)
        labels = [[fold(x, self.year) for x in c.labels] for c in self.spec.printed]
        out = []
        for cell in header["cells"]:
            text = fold(gra.normalise_text(cell["text"]), self.year)
            mine = sorted((w for w in words if header["v0"] < w.vmid < header["v1"]
                           and cell["u0"] < w.umid < cell["u1"]), key=lambda w: w.u0)
            cut = None
            if not any(text in alt for alt in labels):
                for k in range(1, len(mine)):
                    a = fold(" ".join(w.text.strip() for w in mine[:k]), self.year)
                    b = fold(" ".join(w.text.strip() for w in mine[k:]), self.year)
                    if any(a in labels[j] and b in labels[j + 1] for j in range(len(labels) - 1)):
                        gap = (mine[k - 1].u1, mine[k].u0)
                        cut = next((u for u, _a, _b in walls if gap[0] < u < gap[1]),
                                   sum(gap) / 2)
                        break
            if cut is None:
                out.append(cell)
                continue
            out += [{**cell, "text": " ".join(w.text.strip() for w in mine if w.umid < cut),
                     "u1": cut},
                    {**cell, "text": " ".join(w.text.strip() for w in mine if w.umid > cut),
                     "u0": cut}]
        return out

    def split_years(self, header, words, walls):
        """A year's block whose measures no wall divides in the header (2024
        MAE T11 `Anno 2023` over `N. aut. | Valore in €`): the year on the
        first line, one cell per measure, divided where the body's walls are."""
        measures = [c for c in self.spec.printed if c.type == "years"]
        out = []
        for cell in self.split_bare_years(header, words, walls):
            inner = sorted({round(u) for u, _a, _b in walls
                            if cell["u0"] + TOL < u < cell["u1"] - TOL})
            mine = sorted((w for w in words if header["v0"] < w.vmid < header["v1"]
                           and cell["u0"] < w.umid < cell["u1"] and w.text.strip()),
                          key=lambda w: (round(w.v0), w.u0))
            top = geo.row_bands(mine)[0] if mine else []
            over = " ".join(w.text.strip() for w in sorted(top, key=lambda w: w.u0))
            if (len(measures) < 2 or cell.get("over") or len(inner) != len(measures) - 1
                    or not YEAR_HEADING.fullmatch(over)):
                out.append(cell)
                continue
            under = [w for w in mine if w not in top]
            for a, b in zip([cell["u0"]] + inner, inner + [cell["u1"]]):
                text = " ".join(w.text.strip() for w in under if a < w.umid < b)
                out.append({**cell, "over": over, "text": text, "u0": a, "u1": b})
        return out

    def split_bare_years(self, header, words, walls):
        """Two year columns with no wall between their labels (2023 MAE T4
        `2022 2023`, T15 `2016 2017`): one cell per year, divided where a wall
        stands in the gap between the words, else midway."""
        out = []
        for cell in header["cells"]:
            mine = sorted((w for w in words if header["v0"] < w.vmid < header["v1"]
                           and cell["u0"] < w.umid < cell["u1"] and w.text.strip()
                           and w.text.strip() in cell["text"].split()), key=lambda w: w.u0)
            text = cell["text"].split()
            if (not rules.on("bare_year_labels") or len(text) < 2 or len(mine) != len(text)
                    or [w.text.strip() for w in mine] != text
                    or not all(re.fullmatch(r"(19|20)\d\d", t) for t in text)):
                out.append(cell)
                continue
            cuts = [cell["u0"]]
            for a, b in zip(mine, mine[1:]):
                cuts.append(next((u for u, _a, _b in walls if a.u1 < u < b.u0), (a.u1 + b.u0) / 2))
            cuts.append(cell["u1"])
            out += [{**cell, "text": t, "u0": a, "u1": b}
                    for t, a, b in zip(text, cuts, cuts[1:])]
        return out

    def labels_above(self, header, words, levels):
        """A label in a header cell taller than its neighbours, printed over
        the top of theirs (2024 MEF KK `Esportazioni`, beside `ABI`): read
        from the floor over its own column, and only when it is the agreed one."""
        printed = self.spec.printed
        if self.spec.years or len(header["cells"]) != len(printed):
            return
        for cell, col in zip(header["cells"], printed):
            u = (cell["u0"] + cell["u1"]) / 2
            top = max((v for v, a, b in levels
                       if v < header["v0"] - TOL and a - TOL <= u <= b + TOL), default=None)
            if cell["text"].strip() or top is None:
                continue
            text = " ".join(w.text.strip() for w in sorted(
                (w for w in words if top < w.vmid < header["v1"]
                 and cell["u0"] < w.umid < cell["u1"] and w.text.strip()),
                key=lambda w: (round(w.v0), w.u0)))
            if fold(text, self.year) in [fold(x, self.year) for x in col.labels]:
                cell["text"] = text

    def summary_line(self, sp, band):
        """A line under the grid printing an agreed summary (`totals.tsv`) and
        its figures (MEF REL/SALDI `Totali (Imp + Esp.) 6.475.669.142,80 €
        570.708.294,23`): its figures, the k-th labelled `(k)` from the second
        on, as a summary page's. False when it is none."""
        words = sorted(band, key=lambda w: w.u0)
        # One decimal too: 2024 REL/SALDI prints `4.958.593.996,8`.
        figures = [w for w in words if SUMMARY_AMOUNT.search(w.text.strip())]
        label = gra.normalise_text(" ".join(w.text.strip() for w in words
                                            if w not in figures and w.text.strip() != "€"))
        if not figures or not any(rx.search(label) for rx, _expr in self.spec.totals):
            return False
        for k, w in enumerate(figures, 1):
            name = f"{label} ({k})" if k > 1 else label
            self.result.totals.append((sp.pdf_page, sp.printed_page, name, w.text.strip()))
        return True

    def code_in_text(self, row):
        """A code printed beside the second line of its description, both left
        of the grid and read as one cell (2024 MEF REL/SALDI `Esportazioni
        definitive per` / `AA  Istituti di credito`)."""
        keys = [c.key for c in self.order]
        if keys[:2] == ["codice", "voce"] and row[0] and not row[1]:
            found = re.search(r"(?:^|\s)([A-Z]{2}\d?)(?=\s|$)", row[0])
            if found:
                rest = row[0][:found.start()] + row[0][found.end():]
                row[0], row[1] = found.group(1), gra.normalise_text(rest)

    def left_stub(self, cells, header, words):
        """The agreed table opens with unlabelled columns the grid leaves out
        (MEF REL/SALDI: the code and the description stand left of its ruled
        amount columns): they are added, left of the header, divided where the
        lines there start (the widest gaps between line starts)."""
        printed = self.spec.printed
        lo = cells[0]["u0"]
        if len(cells) + 1 == len(printed) and any(printed[-1].labels):
            # The last label printed right of the header box (MAE E `Cat.`).
            hi = cells[-1]["u1"]
            right = sorted((w for w in words if header["v0"] < w.vmid < header["v1"]
                            and w.u0 >= hi - TOL and w.text.strip()), key=lambda w: w.u0)
            text = " ".join(w.text.strip() for w in right)
            if right and fold(text, self.year) in [fold(x, self.year) for x in printed[-1].labels]:
                end = max(w.u1 for w in right)
                return cells + [{"text": text, "u0": hi, "u1": end + (end - hi),
                                 "bold": any(w.bold for w in right)}]
        if len(cells) + 1 == len(printed) and any(printed[0].labels):
            # Its label on the line under the header, left of it (MEF KK1
            # `Istituti di credito`): that line is the header's too.
            under = geo.row_bands([w for w in words if w.vmid > header["v1"] and w.text.strip()])
            first = under[0] if under else []
            text = " ".join(w.text.strip() for w in sorted(first, key=lambda w: w.u0))
            if first and max(w.u1 for w in first) <= lo + TOL and \
                    fold(text, self.year) in [fold(x, self.year) for x in printed[0].labels]:
                header["v1"] = max(w.v1 for w in first)
                return [{"text": text, "u0": min(w.u0 for w in first) - 1, "u1": lo,
                         "bold": any(w.bold for w in first)}] + cells
            return cells
        n = next((i for i, c in enumerate(printed) if any(c.labels)), len(printed))
        if self.spec.years:
            # Year columns print one cell per year: the count says nothing.
            # Their table opens with unlabelled columns when the first agreed
            # column has no label and its header has none left of the years
            # (MAE T5's area).
            n = next((i for i, c in enumerate(printed) if any(c.labels) or c.type == "years"),
                     len(printed))
            if n == 0 or not YEAR.search(cells[0]["text"] + cells[0].get("over", "")):
                return cells
        elif n == 0 or len(cells) + n != len(printed):
            return cells
        if n == 1 and printed[0].type == "block":
            # A block printed under no header cell (T21: `Anno 2022` over each
            # year's block): a column of no width, its value the heading's.
            # Or boxed left of the header, beside its block's first row
            # (2023 T12 `2023`): the column is where those years stand.
            years = [w for w in words if w.vmid > header["v1"] and w.u1 <= lo + TOL
                     and rules.on("year_left_of_header")
                     and YEAR_HEADING.fullmatch(w.text.strip())]
            left = min((w.u0 for w in years), default=lo + 1) - 1
            return [{"text": "", "u0": left, "u1": lo, "bold": False}] + cells
        left = [w for w in words if w.vmid > header["v1"] and w.u1 <= lo + TOL and w.text.strip()]
        starts = sorted({round(min(w.u0 for w in band)) for band in geo.row_bands(left)}
                        | {round(w.u0) for band in geo.row_bands(left)
                           for w in sorted(band, key=lambda w: w.u0)[:1]})
        if len(starts) < n:
            return cells
        gaps = sorted(range(1, len(starts)), key=lambda i: starts[i] - starts[i - 1])[-(n - 1):] \
            if n > 1 else []
        edges = [starts[0] - 1] + [starts[i] - 1 for i in sorted(gaps)] + [lo]
        return [{"text": "", "u0": a, "u1": b, "bold": False}
                for a, b in zip(edges, edges[1:])] + cells

    def box_header(self, words, walls, levels):
        """A header printed in one ruled box with no wall inside it (MAE B6:
        five labels, the column walls starting under the box), or None. The
        box is the header only when its words, left to right, are the agreed
        labels in their order; the columns divide where a body wall stands in
        the gap between two labels, else midway."""
        if self.spec.years or not self.spec.printed:
            return None
        # Unlabelled leading columns stand left of the box (`left_stub`).
        printed = self.spec.printed
        n = next((i for i, c in enumerate(printed) if any(c.labels)), len(printed))
        labels = [[fold(x, self.year) for x in c.labels] for c in printed[n:]]
        if not labels:
            return None
        pairs = list(zip(levels, levels[1:]))
        # No rule over the header (2023 MEF/REL/KK1): the line right above the
        # first rule, its box as tall as that line.
        if levels and rules.on("header_without_top_rule"):
            above = geo.row_bands([w for w in words if w.vmid < levels[0][0] and w.text.strip()])
            if above:
                pairs.append(((min(w.v0 for w in above[-1]) - 1, 0, 0), levels[0]))
        for top, bottom in pairs:
            if bottom[0] - top[0] < geo.ROW_GAP_MIN:
                continue
            inside = sorted((w for w in words if top[0] < w.vmid < bottom[0] and w.text.strip()),
                            key=lambda w: w.u0)
            groups, k = [], 0
            for j, alts in enumerate(labels):
                for end in range(k + 1, len(inside) + 1):
                    if fold(" ".join(w.text.strip() for w in inside[k:end]), self.year) in alts:
                        groups.append(inside[k:end])
                        k = end
                        break
                else:
                    break
            if len(groups) != len(labels) or k != len(inside):
                continue
            edges = [min(w.u0 for w in groups[0]) - 1]
            for a, b in zip(groups, groups[1:]):
                gap = (max(w.u1 for w in a), min(w.u0 for w in b))
                edges.append(next((u for u, v0, _v1 in walls if gap[0] < u < gap[1]
                                   and v0 >= bottom[0] - geo.RULE_TOL), sum(gap) / 2))
            edges.append(max(w.u1 for w in groups[-1]) + 1)
            # The box's own edges, where its walls stand.
            box = [u for u, v0, v1 in walls if v0 <= top[0] + geo.RULE_TOL
                   and v1 >= bottom[0] - geo.RULE_TOL]
            if not top[1] and not top[2]:       # no box: the grid's walls below
                box = [u for u, v0, _v1 in walls if abs(v0 - bottom[0]) <= TOL]
            if len(box) >= 2:
                edges[0], edges[-1] = min(box), max(box)
            cells = [{"text": " ".join(w.text.strip() for w in g), "u0": a, "u1": b,
                      "bold": any(w.bold for w in g)}
                     for g, a, b in zip(groups, edges, edges[1:])]
            box_header = {"cells": cells, "v0": top[0], "v1": bottom[0]}
            box_header["cells"] = self.left_stub(cells, box_header, words)
            return box_header
        return None

    def _refuse(self, pdf_page, labels):
        expected = [c.labels[0] if c.labels else "" for c in self.spec.printed]
        self.result.issues.append(
            (pdf_page, "header", f"printed {labels}, agreed {expected}"))
        return False

    # -- pages ----------------------------------------------------------------

    def read_scan(self, sp):
        """A scanned page already read by OCR (`lib/ocr.py`): its records, each
        flagged so. False when the page is not one."""
        printed = self.spec.printed
        columns = ocr.columns(self.year, sp.doc.name, sp.pdf_page)
        if columns is None:
            return False
        # A `years` column is one scanned column per year, oldest first (3B:
        # the four that close on the edition's).
        # The scanned page's own columns, where the edition names them (3A).
        named = _edition(self.year, "SCAN_COLUMNS", {}).get(self.result.key)
        if named:
            printed = [next(c for c in printed if c.key == key) for key in named]
        span = columns - len(printed) + 1 if any(c.type == "years" for c in printed) else 1
        order, self.year_of = [], {}
        for col in printed:
            for n in range(span if col.type == "years" else 1):
                if col.type == "years":
                    self.year_of[len(order)] = int(self.year) - span + 1 + n
                order.append(col)
        rows = ocr.rows(self.year, sp.doc.name, sp.pdf_page,
                        ["amount" if c.type == "years" else c.type for c in order])
        self.count("ocr")
        self.order, self.v_now = order, None
        self.result.columns = order
        self.result.labels = self.result.labels or [c.labels[0] if c.labels else "" for c in order]
        for row in rows:
            above = self.result.rows[-1] if self.result.rows else None
            if above and rules.on("ocr_record_over_pages") and not row[0] and any(row):
                # A record going on from the page before (Difesa 4).
                above["cells"] = [" ".join(t for t in pair if t)
                                  for pair in zip(above["cells"], row)]
                continue
            self.no_movement_flag = "read by OCR"
            self.emit(sp, "data", row)
        # What the edition read on the page image itself.
        here = (self.result.key, sp.pdf_page)
        self.result.labels = _edition(self.year, "SCAN_LABELS", {}).get(
            self.result.key, self.result.labels)
        if total := _edition(self.year, "SCAN_TOTALS", {}).get(here):
            self.emit(sp, "total", list(total))
        for label, value in _edition(self.year, "SCAN_SUMMARY", {}).get(here, ()):
            self.result.totals.append((sp.pdf_page, sp.printed_page, label, value))
        return True

    def read_page(self, sp):
        if self.read_scan(sp):
            return
        frame, words = page_words(sp, self.frame)
        if not words:
            self.count("illegible")
            return
        walls, levels, self.floor_pieces = _rules(sp, frame, pieces=True)
        if self.key in _edition(self.year, "WRAPPED_STUBS", ()):
            words = _join_stubs(words, walls, levels)
        self.blocks = _rotated_cells(sp, frame, levels)
        foot = _page_number(words, levels)
        words = [w for w in words if w not in foot]
        self.levels, self.words = levels, words
        header = geo.grid_header(sp, words, frame, is_label=gra.is_label_row)
        if header and any(re.search(r"\d,\d\d\b", c["text"]) for c in header["cells"]):
            # Figures for labels: the header's walls stop short of its floor
            # (2024 MAE O2, by 3 pt) and the first row below was taken.
            header = geo.grid_header(sp, words, frame, tol=geo.DOUBLE_RULE,
                                     is_label=gra.is_label_row) or header
        if header:
            header["cells"] = self.left_stub(self.split_merged(header, words, walls),
                                             header, words)
            self.labels_above(header, words, levels)
        else:
            header = self.box_header(words, walls, levels)
        same = self.cells is not None and self.key in _edition(self.year, "SAME_COLUMNS", ())
        if same and header:
            shifted = _shifted_columns(self.cells, walls)
            if shifted:
                header["cells"] = shifted
        if header and (self.cells is None or self.matches(header["cells"])):
            first = self.cells is None
            if not self.accept_header(header["cells"], sp.pdf_page):
                raise Refused(self.result.issues[-1][2])
            if first:
                self.read_caption(sp, [w for w in words if w.vmid < header["v0"]])
            kind, cells, v_top = "header", self.cells, header["v1"]   # as accepted
            self.frame = frame
        elif self.cells is not None and self.summary_page(words):
            return self.read_summary(sp, words)
        elif self.cells is None:
            # Before the first header: the table's own cover (DOG M1 p1,
            # `Esportazione Definitiva (EX) / Riepilogo per operatore / TAB. M1`).
            # It may name the table; it may not hold its figures.
            self.count("cover")
            self.read_caption(sp, words)
            return
        else:
            cells = (same and _shifted_columns(self.cells, walls)) or _page_columns(self.cells, walls)
            if cells is None:
                # No grid: the summary page, perhaps under the table's last rows
                # (MAE L p168: WASS's heading, row and subtotal, then the
                # summary). Those rows are read in the previous page's columns.
                bands = geo.row_bands(words)
                start = next((i for i, b in enumerate(bands) if self.opens_summary(b)), 0)
                if start and getattr(self, "page_cells", None):
                    self.count("continuation")
                    above = [w for b in bands[:start] for w in b]
                    lo, hi = min(w.v0 for w in above), max(w.v1 for w in above)
                    self.read_body(sp, above, [lo - 1, hi + 1], [], first=True)
                    return self.read_summary(sp, [w for b in bands[start:] for w in b])
                return self.read_summary(sp, words)
            kind, v_top = "continuation", None
        self.count(kind)
        u_lo, u_hi = cells[0]["u0"] - TOL, cells[-1]["u1"] + TOL
        mine = [w for w in walls if u_lo <= w[0] <= u_hi]
        floors = [v for v, a, b in levels
                  if b - a >= 0.5 * (u_hi - u_lo) and a <= u_hi and b >= u_lo]
        # The grid's extent is where its walls stand. The floors only extend
        # it downwards (MAE A1 draws walls in its header row alone): above
        # the grid, a page-wide floor is the running head's underline, and
        # taking it as the table's top read `XIX LEGISLATURA` into Difesa 4.
        if v_top is None:
            v_top = min(a for _u, a, _b in mine) - TOL
        # Where the table ends. Its last printed line, page stamp aside,
        # bounds it from below; the grid bounds it more tightly when its walls
        # run through the body (T2: the footnote under the grid is a note, not
        # a row). MAE A1 draws walls in its header and around a few amount
        # boxes only, and rules mid-page around subtotals and groups: there the
        # last line is the bottom.
        lines = [band for band in geo.row_bands(
            [w for w in words if w.text.strip() and w.vmid > v_top and u_lo < w.umid < u_hi])
            if not STAMP.search(" ".join(w.text for w in band))]
        last_line = max((max(w.v1 for w in band) for band in lines), default=v_top)
        spanning = [b for _u, a, b in mine if b - max(a, v_top) >= 0.5 * (last_line - v_top)]
        # Year blocks, each with walls of its own (T12).
        if len(spanning) < 2 and any(c.type == "block" for c in self.spec.printed):
            spanning = [b for b, length in _wall_lengths(mine, v_top)
                        if length >= 0.5 * (last_line - v_top)]
        # A grid closed under its rows (2023 T19): every wall ends on one
        # floor, rows below the header's own between. What follows is prose.
        end = max(b for _u, _a, b in mine) if mine else 0
        if rules.on("closed_grid") and len(mine) >= 2 and all(end - b <= TOL for _u, _a, b in mine) \
                and any(abs(f - end) <= TOL for f in floors) \
                and sum(v_top + TOL < f < end - TOL for f in floors) >= 3:
            spanning = [b for _u, _a, b in mine]
        total, boxed = None, []
        if len(spanning) >= 2:
            # Down to the last wall of the grid, however short: B4 p682 prints a
            # second area under the first, its total in a narrow box of its own.
            v_bottom = max(spanning + floors[-1:] + [b for _u, _a, b in mine]) + TOL
            # A total in a box of its own under the grid, with its own labels
            # (3B's `TOTALE INCASSO`): the grid ends where its walls do.
            walls_end = max(spanning) + TOL
            total, boxed = self.read_total_box([w for w in words if w.vmid > walls_end],
                                               sp, frame)
            if total:
                v_bottom = walls_end
        else:
            v_bottom = last_line + TOL
        # Any word reaching into the grid's columns is the grid's: an operator's
        # heading starts in the margin (F1 p17 `LEE Srl`, its middle 0.4 pt out).
        body = [w for w in words
                if v_top < w.vmid < v_bottom and w.u1 > u_lo and w.u0 < u_hi]
        self.check_outside(sp, words, body + boxed, v_bottom, v_top)
        self.page_cells = cells
        self.read_body(sp, body, [v_top] + [f for f in floors if v_top < f < v_bottom]
                       + [v_bottom], mine, first=(kind == "continuation"))
        if total:
            self.emit(sp, "total", total)

    def matches(self, cells):
        """A header candidate after the first header is one only when it
        prints the agreed labels; else it is a text-only data row (Difesa 4
        p2 opens on `GRECIA, SPAGNA, AUSTRIA.`)."""
        labels = [fold(" / ".join(x for x in (gra.normalise_text(c.get("over", "")),
                                               gra.normalise_text(c["text"])) if x), self.year)
                  for c in cells]
        agreed = list(self.result.labels)
        if getattr(self, "stacked", None):
            # Printed in one cell, as on the first header (N1 `Licenza Data Aut.`).
            k = self.stacked[0]
            agreed[k:k + 2] = [f"{agreed[k]} {agreed[k + 1]}"]
        return labels == [fold(x, self.year) for x in agreed]

    def count(self, kind):
        self.result.pages[kind] = self.result.pages.get(kind, 0) + 1

    def read_total_box(self, below, sp, frame):
        """A total printed in a box of its own under the grid, with its own
        labels (3B: `TOTALE INCASSO` over `2022 ... 2025 | Nel quadriennio`):
        a `total` row, each value under the table column of the same label.
        (row, the box's words), or (None, []) when there is none or a label
        matches no column: its words stay outside the table, an issue."""
        if not below:
            return None, []
        box = geo.grid_header(sp, below, frame, is_label=gra.is_label_row)
        if not box:
            return None, []
        # The title is over the labels, or the line above them in the box's width.
        u0, u1 = box["cells"][0]["u0"], box["cells"][-1]["u1"]
        above = [w for w in below if w.vmid < box["v0"] and u0 < w.umid < u1]
        title = " ".join(dict.fromkeys(c.get("over", "") for c in box["cells"] if c.get("over"))) \
            or " ".join(w.text.strip() for w in sorted(above, key=lambda w: w.u0))
        if not TOTAL_LEAD.match(title):
            return None, []
        mine = [fold(c["text"], self.year) for c in self.cells]
        at = []
        for c in box["cells"]:
            label = fold(gra.normalise_text(c["text"]), self.year)
            if label not in mine:
                return None, []
            at.append(mine.index(label))
        values = [w for w in below if w.vmid > box["v1"]]
        row = [""] * len(self.order)
        row[0] = title
        used = above + [w for w in below if box["v0"] < w.vmid < box["v1"]]
        for c, i in zip(box["cells"], at):
            inside = [w for w in values if c["u0"] < w.umid < c["u1"]]
            row[i] = " ".join(w.text.strip() for w in inside)
            used += inside
        return row, used

    def read_caption(self, sp, words):
        """The table's caption: each printed line above its first header, and
        a cover page's, as printed (maintainer, 2026-10-25), its `TAB. M1`
        too. The page stamp and the running head are furniture; a printed
        amount is no caption, and stays an issue."""
        for band in geo.row_bands(words):
            text = " ".join(" ".join(w.text for w in sorted(band, key=lambda w: w.u0)).split())
            if text and not RUNNING_HEAD.search(text) and (
                    not STAMP.search(text) or re.fullmatch(r"TAB\.?\s*\S+", text)):
                self.result.caption.append(text)
                heading = YEAR_HEADING.fullmatch(text)
                if heading and self.headless_block():
                    self.heading = heading.group(1)     # the first block's (T21)
        for w in words:
            if AMOUNT_WORD.search(w.text):
                self.result.issues.append(
                    (sp.pdf_page, "outside", f"amount {w.text!r} outside the table"))

    def check_outside(self, sp, words, body, v_bottom, v_top=None):
        """Words outside the body. A note under the table is kept, the page
        stamp is furniture; any other line under the table, a word beside the
        grid within its height, and a printed amount anywhere outside it, is
        an issue: never silently dropped."""
        inside = set(map(id, body))
        rest = [w for w in words if id(w) not in inside]
        if v_top is not None:
            for band in geo.row_bands([w for w in rest if v_top < w.vmid < v_bottom]):
                text = " ".join(w.text.strip() for w in band)
                if text and not STAMP.search(text):
                    self.result.issues.append(
                        (sp.pdf_page, "outside", f"{text[:60]!r} beside the table"))
                inside.update(map(id, band))
        below = [b for b in geo.row_bands([w for w in rest if w.vmid > v_bottom])]
        noting = False
        for band in below:
            text = " ".join(w.text for w in band)
            if STAMP.search(text):
                pass                # the page stamp: furniture, after a note too
            elif is_note(text) or noting:
                noting = True
                self.result.notes.append((sp.pdf_page, sp.printed_page, text))
            elif not self.summary_line(sp, band):
                self.result.issues.append(
                    (sp.pdf_page, "outside", f"line {text[:60]!r} under the table"))
            inside.update(map(id, band))
        for w in rest:
            if id(w) not in inside and AMOUNT_WORD.search(w.text):
                self.result.issues.append(
                    (sp.pdf_page, "outside", f"amount {w.text!r} outside the table"))

    def label_line(self, sp, band):
        """A line that is a label, not a row: kept as a note. A colour legend's
        label (T15 `scadute`), or text in value columns only, running across
        their walls (T15's `Totali per anno`, a merged cell under the total
        row): a value column never holds text. True when taken."""
        text = gra.normalise_text(" ".join(w.text for w in sorted(band, key=lambda w: w.u0)))
        legend = {label for c in self.spec.colours for label in c.colour}
        cells = getattr(self, "page_cells", None) or []
        values = [(c["u0"], c["u1"]) for c, col in zip(cells, self.order or [])
                  if col.type in ("years", "amount", "number")]
        inner = [u for (a, b) in values for u in (a, b)]
        crossing = (values and re.search(r"[^\W\d_]{3}", text)
                    and not any(gra.parse_number(w.text.strip()) is not None for w in band)
                    and not NO_MOVEMENT.search(text)
                    and all(any(a - 1 <= w.u0 and w.u1 <= b + 1 for a, b in
                                [(min(inner), max(inner))]) for w in band)
                    and any(w.u0 < u - 1 and w.u1 > u + 1 for w in band for u in inner))
        if text in legend or crossing:
            self.result.notes.append((sp.pdf_page, sp.printed_page, text))
            return True
        return False

    def opens_summary(self, band):
        """A line opening with an agreed summary label (`totals.tsv`), its words
        left of the grid's value columns: MAE H1 `Totale Autorizzazioni :`.
        Only for a table whose summary is a page or a block of lines (`count`,
        `sum ... over subtotal` rules), not a grid's own total row."""
        if not any(e.split()[0] == "count" or e.endswith("over subtotal")
                   for _rx, e in self.spec.totals):
            return False
        text = gra.normalise_text(" ".join(w.text.strip() for w in sorted(band, key=lambda w: w.u0)))
        return any(rx.match(text) for rx, _e in self.spec.totals)

    def read_summary(self, sp, words):
        """The table's printed summary, as (label, value) pairs.

        MAE A1 p606: a label may run over several lines (`Di cui relativi a
        trasformazione ... temporanee` / `relative a Programmi
        Intergovernativi` / `:`), each line without a value continuing it until
        a `:` closes it; a line without a value after a closed label heads the
        lines under it (`Totali parziali per tipo valuta:` over `AED`, `BGN`,
        ...: `Totali parziali per tipo valuta: AED`; the line with no currency,
        `Totali parziali per tipo valuta`); a value followed by `%` is
        labelled `<label> (%)`."""
        self.count("summary")
        entries, section, opening = [], "", ""    # [label, [(value, is_percent)]]
        for band in geo.row_bands(words):
            band = sorted(band, key=lambda w: w.u0)
            if is_note(" ".join(w.text.strip() for w in band)):
                self.result.notes.append((sp.pdf_page, sp.printed_page,
                                          gra.normalise_text(" ".join(w.text for w in band))))
                continue
            values, text = [], []
            # A percentage is `N %` (A1) or `(pari a N %)` (G2), after its value.
            band = [w for w in band if not re.fullmatch(r"\(\s*pari\s+a", w.text.strip())]
            for i, w in enumerate(band):
                shape = gra.value_shape(w.text)
                glued = re.fullmatch(r"([\d.,]+)\s*%\)?", w.text.strip())
                if glued and values:
                    values.append((glued.group(1), True))   # `3,43 %)` in one word (E p1037)
                elif shape in (gra.SHAPE_NUMBER, gra.SHAPE_CURRENCY) or (
                        shape == gra.SHAPE_CODE and values == [] and text):
                    pct = i + 1 < len(band) and band[i + 1].text.strip() in ("%", "%)")
                    values.append((w.text, pct))
                elif w.text.strip() not in (("%", "%)", ")") if rules.on("join_past_blanks")
                                           else ("%", "%)")):
                    text.append(w.text)
            text = gra.normalise_text(" ".join(text))
            if STAMP.search(text):
                continue
            if not values:
                if entries and not entries[-1][0].endswith(":"):
                    entries[-1][0] = f"{entries[-1][0]} {text}".strip()
                elif text.endswith(":"):
                    section = text
                else:
                    # A label's first line, its values on the next (B4 `di cui
                    # relativi a trasformazioni ... operazioni` / `temporanee ...`).
                    opening = f"{opening} {text}".strip()
                continue
            label = " ".join(x for x in (section, opening, text) if x)
            opening = ""
            entries.append([label, values])
        for label, values in entries:
            label = gra.normalise_text(re.sub(r"\s*:+$", "", label))
            # A second value on the line is labelled `(2)` (G2: `Totale : 556
            # 1.977.363.805,02`), a percentage `(%)`.
            k = 0
            for raw, pct in values:
                k += not pct
                name = f"{label} (%)" if pct else (f"{label} ({k})" if k > 1 else label)
                self.result.totals.append((sp.pdf_page, sp.printed_page, name, raw))

    # -- records --------------------------------------------------------------

    def read_body(self, sp, body, edges, walls, first):
        # The page stamp is furniture, inside the grid too (MAE B6 p693).
        bands = [b for b in self.lines(geo.row_bands(body))
                 if not STAMP.search(" ".join(w.text.strip() for w in b))
                 and not self.label_line(sp, b)]
        # The summary may start on a page that repeats the header (MAE H1
        # p110), or under its last rows: from its first agreed label on, the
        # page is the summary's, never more of the record above.
        start = next((i for i, b in enumerate(bands) if self.opens_summary(b)), None)
        if start is not None:
            self.read_summary(sp, [w for b in bands[start:] for w in b])
            bands = bands[:start]
        bands = give_back(bands)
        moved = self.centred_carry(bands, edges)
        for lo, hi in zip(edges, edges[1:]):
            box = [b for b in bands if lo <= min(w.v0 for w in b) < hi]
            rows = [geo.cell_matrix([b], self.page_cells)[0] for b in box]
            for k, b in enumerate(box):
                for i, text in moved.get(id(b), {}).items():
                    rows[k][i] = text
            keep = [k for k, r in enumerate(rows) if any(r) or id(box[k]) not in moved]
            box, rows = [box[k] for k in keep], [rows[k] for k in keep]
            if not box:
                continue
            # `(*) ...` closing a box (B1's last `di cui` line): the asterisk's
            # note, not more of the line's label.
            notes = [i for i, r in enumerate(rows) if i and not self.has_value(r)
                     and FOOTNOTE.match(" ".join(t for t in r if t))]
            for i in notes[:1]:
                self.result.notes.append((sp.pdf_page, sp.printed_page,
                                          " ".join(" ".join(t for t in r if t) for r in rows[i:])))
                box, rows = box[:i], rows[:i]
            if self.spec.colours:
                # A band captioning the year columns under the total (2024 MAE
                # T15 `Totali per anno`): words only, none in the first column.
                for i in [i for i, r in enumerate(rows) if any(r) and not r[0]
                          and not self.has_value(r)
                          and all(c.type == "years" and not re.search(r"\d", t)
                                  for t, c in zip(r, self.order) if t)][::-1]:
                    self.result.notes.append((sp.pdf_page, sp.printed_page,
                                              " ".join(t for t in rows[i] if t)))
                    box, rows = box[:i] + box[i + 1:], rows[:i] + rows[i + 1:]
                if not box:
                    continue
            box, rows = self.unbroken(box, rows)
            valued = [r for r in rows if self.has_value(r)]
            # A box is one record only where the column walls run through it
            # (T2, Difesa 4, EE): A1 draws walls in its header alone, and its
            # subtotal and the next operator's name share a box.
            walled = sum(1 for _u, a, b in walls if a <= lo + TOL and b >= hi - TOL) >= 2
            # Lines a unit ties together (`riga_<unit>` opened by a printed
            # text column: B6's programmes under a country) are rows of their own;
            # a box round a carried name's lines (MAE P1's operators) is joined.
            opener = {c.of for c in self.spec.units if c.of}
            united = any(c.key in opener and c.type == "text" for c in self.order)
            # A box holding the header again or a block's year heading (T21)
            # is no wrapped record: its lines are placed one by one.
            marked = any(self.repeats_header([gra.normalise_text(t) for t in r])
                         or YEAR_HEADING.fullmatch(" ".join(t for t in r if t).strip())
                         for r in rows)
            if walled and len(valued) <= 1 and len(rows) > 1 and not united and not marked:
                joined = [" ".join(filter(None, col)) for col in zip(*rows)]
                words = [w for b in box for w in b]
                self.place(sp, joined, None, first, v=sum(w.vmid for w in words) / len(words))
            else:
                for band, row in zip(box, rows):
                    self.place(sp, self.label_outside(row, band, walls), band, first)
            first = False

    def unbroken(self, box, rows):
        """A figure too wide for its column, its last characters on the next
        line of the cell (2024 MAE T10 `155.013.203,5` / `7`): one figure. The
        box is then one record, its name centred between the two lines."""
        if not self.spec.years or len(rows) < 2:
            return box, rows
        rows = [list(r) for r in rows]
        tails = set()
        for k, row in enumerate(rows):
            mine = [(i, t) for i, t in enumerate(row) if t]
            heads = {i: next((h for h in range(k - 1, -1, -1) if h not in tails and rows[h][i]),
                             None) for i, _t in mine}
            if (mine and all(re.fullmatch(r"\d{1,2}%?|%", t) and heads[i] is not None
                             and re.search(r"[\d,]$", rows[heads[i]][i]) for i, t in mine)
                    and any("," in rows[heads[i]][i] for i, _t in mine)):
                for i, t in mine:
                    rows[heads[i]][i] += t
                tails.add(k)
        if not tails:
            return box, rows
        joined = [" ".join(filter(None, (r[i] for k, r in enumerate(rows) if k not in tails)))
                  for i in range(len(rows[0]))]
        return [[w for b in box for w in b]], [joined]

    def centred_carry(self, bands, edges):
        """The box the rules crossing a unit's column draw (a `carry` column, or
        one opening a `riga_<unit>`) holds one value of it, its lines wherever
        they stand. With one record in it, every line of the box is that
        record's: N1 prints HYPERTAC's licence over its row, its date under it.
        With several, the column's lines are joined onto the box's first record:
        MAE P1 centres an operator's name in its box (`WASS SUBMARINE` /
        `SYSTEMS SRL` under the box's first record); N1 rules each movement but
        not the operator's column (`BAYKAR PIAGGIO AEROSPACE` / `SPA` across
        two). They are one value when closer than records are (LOCKHEED's two
        lines, 8.8 pt apart, the records 12.8 pt, a record printed between
        them); lines a record's pitch apart would be two values: left as
        printed, but for a licence's date. Returns {id(band): {column: text}}."""
        out = {}
        openers = {c.of for c in self.spec.units if c.of}
        stacked = getattr(self, "stacked", None)

        def figures(row):       # a record's line: a licence number alone is none,
            return any(t and (c.type in ("amount", "number")      # `Senza movimentazioni` is one
                              or NO_MOVEMENT.search(t)) for t, c in zip(row, self.order))

        tops = sorted(min(w.v0 for w in b) for b in bands
                      if figures(geo.cell_matrix([b], self.page_cells)[0]))
        steps = sorted(b - a for a, b in zip(tops, tops[1:]))
        pitch = steps[len(steps) // 2] if steps else 0

        def row_of(band):
            row = geo.cell_matrix([band], self.page_cells)[0]
            for c, text in out.get(id(band), {}).items():
                row[c] = text
            return row

        def put(band, c, text):
            out.setdefault(id(band), {})[c] = text

        for i, col in enumerate(self.order or []):
            # MAE M1's `n.` stands beside its operator, centred in the same box.
            carried = col.type == "carry" or (col.key == "n" and col.type == "code")
            if (not carried and col.key not in openers) or i >= len(self.page_cells):
                continue
            u0, u1 = self.page_cells[i]["u0"], self.page_cells[i]["u1"]
            # A rule across the column: pieces at one height covering most of it.
            cover = {}
            for v, a, b in self.floor_pieces:
                if edges[0] < v < edges[-1]:
                    key = next((k for k in cover if abs(k - v) <= TOL), v)
                    cover[key] = cover.get(key, 0) + max(0, min(b, u1) - max(a, u0))
            cuts = [v for v, c in cover.items() if c >= 0.5 * (u1 - u0)]
            if not cuts:
                continue                # the column is not ruled: no box to go by
            cuts = [edges[0]] + sorted(cuts) + [edges[-1]]
            for lo, hi in zip(cuts, cuts[1:]):
                box = [b for b in bands if lo <= min(w.v0 for w in b) < hi]
                rows = [row_of(b) for b in box]
                # The header printed again over the page's first box (N1 p182).
                labels = [fold(x, self.year) for x in col.labels if x]
                head = [k for k, r in enumerate(rows) if fold(r[i], self.year) in labels]
                box, rows = box[max(head, default=-1) + 1:], rows[max(head, default=-1) + 1:]
                lines = [k for k, r in enumerate(rows) if i < len(r) and r[i]]
                valued = [k for k, r in enumerate(rows) if figures(r)]
                if not lines or len(rows) < 2:
                    continue
                if (rules.on("label_centred_in_block") and col.key == "movimentazioni"
                        and len(valued) > 1):
                    firsts = centred_blocks(box, lines, valued, pitch)
                    if firsts:
                        texts = [rows[k][i] for k in lines]
                        for k in lines:
                            put(box[k], i, "")
                        for k, text in zip(firsts, texts):
                            put(box[k], i, text)
                        continue
                if len(valued) == 1:
                    # A line of the unit's value with nothing the record prints
                    # already joins the record (N1: the licence over its row,
                    # its date and its previous licences under it); a line
                    # printing what the record does is a record of its own (B7's
                    # programmes under a country).
                    t = valued[0]
                    alone = [k for k in lines if k != t and not figures(rows[k])
                             and all(not x or c == i or not rows[t][c] or self.order[c].type == "text"
                                     for c, x in enumerate(rows[k]))]
                    if not alone:
                        continue
                    joined = {}
                    for k in sorted(alone + [t]):
                        for c, x in enumerate(rows[k]):
                            if x:
                                joined.setdefault(c, []).append(x)
                    if stacked and len(joined.get(stacked[0], [])) > 1:
                        # The licence over its date in one cell: the date's own column.
                        joined.setdefault(stacked[1], []).extend(joined[stacked[0]][1:])
                        joined[stacked[0]] = joined[stacked[0]][:1]
                    for c, texts in joined.items():
                        put(box[t], c, " ".join(texts))
                    for k in alone:
                        for c, x in enumerate(rows[k]):
                            if x:
                                put(box[k], c, "")
                    continue
                at = [min(w.v0 for w in box[k]) for k in lines]
                # A licence's date is under it however far (PIETRO ROSA's, a row between).
                apart = not (stacked and i == stacked[0]) and any(
                    b - a >= 0.85 * pitch for a, b in zip(at, at[1:]))
                if len(valued) >= 2 and not carried:
                    # A list of the unit's own over several lines, closer than its
                    # rows (N1 59651's previous licences): one value, its first line's.
                    for c, other in enumerate(self.order):
                        if c == i or other.type != "text":
                            continue
                        mine = [k for k, r in enumerate(rows) if r[c]]
                        runs = []
                        for k in mine:
                            if runs and min(w.v0 for w in box[k]) - min(
                                    w.v0 for w in box[runs[-1][-1]]) < 0.85 * pitch:
                                runs[-1].append(k)
                            else:
                                runs.append([k])
                        # A list has a line of its own: printing nothing else
                        # (`35115-41359`); each of E's records prints its `EUR`.
                        alone = {k for k in mine if not any(x for j, x in enumerate(rows[k])
                                                            if j != c)}
                        for run in (r for r in runs if len(r) > 1 and alone & set(r)):
                            put(box[run[0]], c, " ".join(rows[k][c] for k in run))
                            for k in run[1:]:
                                put(box[k], c, "")
                centred = rules.on("value_centred_between_lines")
                if len(valued) < 2 or lines == [valued[0] if centred else 0] or apart:
                    continue
                # The box's first record, whose line may stand under a value
                # centred between two (2023 N1 53776).
                first = box[valued[0] if centred else 0]
                texts = [rows[k][i] for k in lines]
                for k in lines:
                    put(box[k], i, "")
                if stacked and i == stacked[0]:
                    put(first, stacked[1], " ".join(texts[1:]))
                    texts = texts[:1]
                put(first, i, " ".join(texts))
        return out

    def label_outside(self, row, band, walls):
        """A row label printed left of its line's walls, outside the box its
        values are in (T20's `Altri`, `TOTALE`, right-aligned under the stub
        and `Pos.`): the first column's, wherever its width reaches."""
        lead = next((i for i, t in enumerate(row) if t), None)
        if (not lead or self.order[0].type not in TEXT_TYPES
                or self.order[lead].type in TEXT_TYPES | {"code"}
                or gra.value_shape(row[lead]) in VALUE_SHAPES):
            return row          # only a label in a column of values (T20's `Pos.`)
        v = sum(w.vmid for w in band) / len(band)
        crossing = [u for u, a, b in walls if a - TOL <= v <= b + TOL]
        cell = self.page_cells[lead]
        mine = [w for w in band if cell["u0"] < w.umid < cell["u1"]]
        if crossing and mine and max(w.u1 for w in mine) <= min(crossing) + TOL:
            row = list(row)
            row[0], row[lead] = row[lead], ""
        return row

    def lines(self, bands):
        """A band printed inside the height of the line above, in columns
        that line leaves empty, is part of that line. MAE A1 sets some
        customs values 3-4 pt low (p181 `105.500,00` at v 137.4-138.9 under
        a line at 133.7-138.7): read as a line of its own, its authorisation
        looked customs-free and entered the EURO subtotal."""
        out = []
        for band in bands:
            if out:
                above = out[-1]
                taken = {i for i, t in enumerate(
                    geo.cell_matrix([above], self.page_cells)[0]) if t}
                mine = {i for i, t in enumerate(
                    geo.cell_matrix([band], self.page_cells)[0]) if t}
                if (all(w.vmid <= max(x.v1 for x in above) for w in band)
                        and not taken & mine):
                    above.extend(band)
                    continue
                # A category's description wrapped to the next line (2023 MAE
                # B7): words under the description alone. A category's own line
                # prints its code.
                told = next((i for i, c in enumerate(self.order or [])
                             if c.key == "descrizione_categoria_materiali"), None)
                if rules.on("wrapped_category") and told and mine == {told} and told - 1 in taken:
                    above.extend(band)
                    continue
                level = _on_line(band, above)
                above.extend(level)
                band = [w for w in band if w not in level]
                if not band:
                    continue
                if rules.on("amounts_set_low") and self.set_low(band, out):
                    continue
            out.append(list(band))
        return out

    def set_low(self, band, out):
        """N1's amounts set under the rest of their row, past the height of
        it (3 pt, or 10 with the licence's date between): a band of amounts
        naming no country, given to the last line holding a figure when that
        one counts shipments and has no amount. A row of their own would lose
        the country. True when given."""
        if not self.order:
            return False
        cells = geo.cell_matrix([band], self.page_cells)[0]
        mine = [self.order[i] for i, t in enumerate(cells) if t]
        if not any(c.type == "amount" for c in mine) or any(c.key == "paese" for c in mine):
            return False
        for above in reversed(out):
            had = [self.order[i] for i, t in enumerate(
                geo.cell_matrix([above], self.page_cells)[0]) if t]
            kinds = {c.type for c in had}
            if not kinds & {"amount", "number"}:
                continue
            low = min(w.v0 for w in band) - max(w.v0 for w in above)
            if "amount" in kinds or not 0 < low < 12:
                return False
            above.extend(band)
            return True
        return False

    def has_value(self, row):
        """A value in a column that holds values. In a text column a value's
        shape is only a wrapped description's last line (DOG M `(CLIN` /
        `5)`, MAE A1 `CAL.` / `5,56`): it does not make the line a record."""
        # A value may carry a comment after it in its cell: B4's
        # `265.139.737,31 (pari a 3,43 %)`.
        return any(gra.value_shape(t.split(" (")[0].strip()) in VALUE_SHAPES
                   for t, col in zip(row, self.order) if t and col.type not in TEXT_TYPES)

    def no_movement(self, row):
        """`nessuna movimentazione di materiale ...` printed in a value
        column: the row of an operator with no movement, its own record. The
        text leaves the cell, the value is 0 (maintainer, 2026-10-25: a
        correction, in the row's flags). Edits `row`; returns the flag."""
        if rules.on("no_movement_from_text_column"):
            self._move_no_movement(row)
        for i, (t, col) in enumerate(zip(row, self.order)):
            m = NO_MOVEMENT.search(t) if t else None
            if not m or col.type not in ("amount", "number"):
                continue
            printed = NO_MOVEMENT.sub("", t).strip()
            row[i] = printed or "0"
            self.no_movement_flag = (f"no movement: printed {t!r}" if printed
                                     else f"corrected: printed {t!r}, stored 0")
            return self.no_movement_flag
        return None

    def _move_no_movement(self, row):
        """The sentence across merged cells may begin in the text column left of
        the values (2022 MAE P1): on a line with no value of its own it is the
        first value column's. Edits `row`."""
        values = [i for i, c in enumerate(self.order) if c.type in ("amount", "number")]
        if not values or any(row[i] for i in values):
            return
        for i, t in enumerate(row[:values[0]]):
            if t and NO_MOVEMENT.fullmatch(t.strip()):
                row[i], row[values[0]] = "", t.strip()
                return

    def stacked_line(self, row):
        """MAE T4 prints a record on three lines: the values, then the band's
        label and counts, then each value's % under it. A line printing only
        the last run's values, no label, is the record's: below a record whose
        values are filled, its stacked measure; else held for the label line.
        Edits `row` (the held values join it); True when the line is taken."""
        stack = getattr(self, "stacked_years", None)
        if not stack:
            return False
        filled = {i for i, t in enumerate(row) if t}
        held = self.__dict__.pop("held_values", None)
        if filled and filled <= set(stack):
            last = self.last()
            # A total stacks its measure too (T4's TOTALE: `100%` under each value).
            if (last is not None and last["kind"] in ("data", "total") and held is None
                    and all(last["cells"][i] for i in filled)
                    and not any(last["cells"][j] for i in filled for j in stack[i])):
                for i in filled:
                    last["cells"][stack[i][0]] = row[i]
                return True
            self.held_values = row
            return True
        if held:
            for i, t in enumerate(held):
                if t and not row[i]:
                    row[i] = t
        return False

    def headless_block(self):
        """The agreed table opens with a `block` printed under no header cell."""
        first = self.spec.printed[0] if self.spec.printed else None
        return first is not None and first.type == "block" and not any(first.labels)

    def repeats_header(self, row):
        """A line printing the agreed labels again, two at least, each in its
        own column (T12 prints its header over every year's block)."""
        hits = 0
        for text, col in zip(row, self.order):
            if not text:
                continue
            if fold(text, self.year) not in [fold(x, self.year) for x in col.labels if x]:
                return False
            hits += 1
        return hits >= 2

    def upright_block(self, cell, v, band):
        """The label printed upright in a cell spanning several rows (T12's
        year, T7's area): the words in the column between the floors that
        cross it above and below this row, but those of `band`."""
        u = (cell["u0"] + cell["u1"]) / 2
        crossing = sorted(lv[0] for lv in self.levels if lv[1] - TOL <= u <= lv[2] + TOL)
        above = max((x for x in crossing if x < v), default=None)
        below = min((x for x in crossing if x > v), default=None)
        if above is None or below is None:
            return ""
        mine = set(map(id, band))
        words = sorted((w for w in self.words if cell["u0"] < w.umid < cell["u1"]
                        and above < w.vmid < below and id(w) not in mine),
                       key=lambda w: (round(w.v0), w.u0))
        return " ".join(" ".join(w.text for w in words).split())

    def place(self, sp, row, band, first, v=None):
        """A record, a group heading, or the continuation of the record above.
        `v`: where a row joined from a box's lines stands (it has no band)."""
        row = [gra.normalise_text(t) for t in row]
        self.v_now = sum(w.vmid for w in band) / len(band) if band else v
        if self.stacked_line(row):
            return
        a, b = getattr(self, "stacked", (None, None))
        if a is not None and row[a] and not row[b] and gra.value_shape(row[a]) == "date":
            row[a], row[b] = "", row[a]          # the stacked cell's date (N1)
            # A name beside that date, its first line beside the number: the
            # rest of it (2024 p1006 `PIAGGIO AERO` / `INDUSTRIES S.p.A.`).
            above = self.last()
            if (row[0] and above and above["kind"] == "data" and above["pdf_page"] == sp.pdf_page
                    and above["cells"][0] and above["cells"][a] and not above["cells"][b]
                    and not above["carried"]):
                above["cells"][0] += " " + row[0]
                row[0] = ""
                if (self.result.rows[-1] is above
                        and not any(t and above["cells"][i] for i, t in enumerate(row))):
                    # one record: placed again as the single line it is
                    row = [t or u for t, u in zip(above["cells"], row)]
                    self.result.rows.pop()
        # A name hyphenated over two movements of one licence (2024 N1 p1005
        # `MAADS -` / `GRIFO`): one programme, printed once.
        if a is not None:
            above = self.last()
            i = next((k for k, c in enumerate(self.order) if c.key == "programma"), None)
            if (i is not None and row[i] and not row[a] and above and above["kind"] == "data"
                    and above["pdf_page"] == sp.pdf_page and above["cells"][i].endswith(" -")):
                above["cells"][i] += " " + row[i]
                row[i] = ""
        if self.repeats_header(row):
            return              # the header printed again inside the grid (T12, each year)
        text = " ".join(t for t in row if t)
        heading = YEAR_HEADING.fullmatch(text)
        if heading and not self.has_value(row) and self.headless_block():
            self.heading = heading.group(1)
            return
        if (band is not None or v is not None) and any(row):
            # A `block` column's label stands in a cell spanning its rows (T13).
            v = v if band is None else sum(w.vmid for w in band) / len(band)
            for i, col in enumerate(self.order):
                if col.type == "block":
                    # The whole cell, every line of it, on each of its rows
                    # (T7 prints an area on two lines over three rows).
                    cell = self.page_cells[i]
                    row[i] = " ".join(text for u, v0, v1, text in self.blocks
                                      if cell["u0"] < u < cell["u1"] and v0 < v < v1) \
                        or self.upright_block(cell, v, ()) or row[i] \
                        or (getattr(self, "heading", "") if not any(col.labels) else "")
                    # A year named beside its block's first row alone (2023
                    # T22): the rows under it are that year's too.
                    if rules.on("year_beside_first_row") and not any(col.labels) \
                            and YEAR_HEADING.fullmatch(row[i]):
                        self.heading = row[i]
        if not any(row):
            return
        self.no_movement(row)
        self.code_in_text(row)
        text = " ".join(t for t in row if t)
        if not self.has_value(row) and (FOOTNOTE.match(text) or NULL_VALUES.match(text)):
            # `(*) ...` under the summary lines (B1): the asterisk's note.
            self.result.notes.append((sp.pdf_page, sp.printed_page, text))
            return
        # A total row opens on its label (`Totale complessivo`); a description
        # that mentions a total (`... TOTALE ...` in A1's Materiale) is not one.
        # The row's label: its first cell, or the first beside a block's value
        # when that one opens a total (T12: the year, then `Totale`; T7 prints
        # `TOTALE` in the block's own column).
        lead = next(t for t in row if t)
        beside = next((t for t, c in zip(row, self.order) if t and c.type != "block"), lead)
        if not TOTAL_LEAD.match(lead) and TOTAL_LEAD.match(beside):
            lead = beside
        # A row named as a block's total in the agreed rule, belonging to no
        # block (MAE T5 `In Mio EUR` under its block): that block's total.
        targets = {t for c in self.order if c.type == "block" and c.against
                   for t in c.against.values()}
        blockless = all(not t for t, c in zip(row, self.order) if c.type == "block")
        is_total = (bool(TOTAL_LEAD.match(lead)) or (lead in targets and blockless)) \
            and self.has_value(row)
        if (not self.has_value(row) and self.result.rows
                and any(rx.search(lead) for rx, _expr in self.spec.totals)):
            # A summary's label on a line of its own (`di cui:` under N2's
            # total): the table's line, not more of the row above.
            return self.emit(sp, "line", row)
        if not is_total and not self.has_value(row):
            # A group heading is one run of text starting in the first column
            # (A1 `A.C.S.A. STEEL FORGINGS S.P.A.`); one in a later column is
            # the wrapped description of the record above.
            # On a page's first line too, after a subtotal: nothing continues
            # a subtotal (MAE I p1154 opens on `OCEANIA`).
            closed = (self.last() or {}).get("kind") == "subtotal"
            if band is not None and rules.on("heading_among_blanks"):
                band = [w for w in band if w.text.strip()] or band
            if (self.spec.group and band is not None and (not first or closed)
                    and len(geo.column_bands(band)) == 1
                    and min(w.u0 for w in band) < self.page_cells[0]["u1"]):
                text = " ".join(w.text.strip() for w in band)
                if is_note(text):
                    # Where a heading would be: a footnote (B4 `(*) ...`; D, I `LE
                    # AUTORIZZAZIONI CON VALORE NULLO ...`). A record's wrapped line
                    # is never one: it continues the record, above.
                    self.result.notes.append((sp.pdf_page, sp.printed_page, text))
                    return
                heading = " ".join(w.text for w in band)
                above = self.result.rows[-1] if self.result.rows else None
                if above is not None and above["kind"] == "group" and not first:
                    if above["pdf_page"] != sp.pdf_page:
                        if gra.normalise_text(heading) == gra.normalise_text(above["group"]):
                            # Closing a page with no row under it, printed again
                            # atop the next (MAE A1 p106-107 `CALZONI S.r.L.`).
                            return
                    else:
                        # The heading's second line, no row between (MAE L `...
                        # IMPIANTI` / `SPECIALI`): one heading.
                        self.group = above["group"] = gra.normalise_text(f"{above['group']} {heading}")
                        return
                self.group = heading
                self.emit(sp, "group", [], group=self.group)
                return
            last = self.last()
            # A rule drawn between the record above and this line: a row of its
            # own, however little it prints (MAE T8.3 `ECUADOR`, no figure in
            # five years). A wrapped label has no rule inside it.
            if (last is not None and last["kind"] == "data" and band is not None
                    and self.spec.years and row[0] and not any(row[1:])
                    and self.ruled_since(last, sp, band)):
                return self.emit(sp, "data", row, group=self.group)
            # Under a unit opened by a text column (B6, B7: a country), a line
            # filling a cell already filled is the unit's next row, not more of it.
            opener = {c.of for c in self.spec.units if c.of}
            textual = any(c.key in opener and c.type == "text" for c in self.order)
            if (textual and last is not None and last["kind"] == "data"
                    and any(t and last["cells"][i] for i, t in enumerate(row))):
                return self.emit(sp, "data", row, group=self.group)
            if last is not None and (first or band is not None):
                prefix = self.__dict__.setdefault("carry_prefix", {})
                for i, text in enumerate(row):
                    if not text:
                        continue
                    if self.order[i].type == "carry" and i in last.get("carried", ()):
                        # Not more of a value carried down: the next one's
                        # first line (MAE P1 `IVECO DEFENCE` / `VEHICLES S.P.A.`).
                        prefix[i] = f"{prefix.get(i, '')} {text}".strip()
                        continue
                    last["cells"][i] = f"{last['cells'][i]} {text}".strip()
                return
        named = SUBTOTAL_TAIL.match(lead) if self.has_value(row) else None
        if is_total:
            kind = "total"
        elif named:
            return self.emit(sp, "subtotal", row, group=self.group or named.group(1))
        elif self.spec.group and self.only_amounts(row):
            kind = "subtotal"
        elif any(rx.search(lead) for rx, _expr in self.spec.totals) and self.has_value(row):
            # A summary line in the grid, known by its label (T20's `Altri`, the
            # `di cui` shares under B4's total): the table's, no group's.
            return self.emit(sp, "line", row)
        else:
            kind = "data"
        self.emit(sp, kind, row, group=self.group if kind != "total" else None)

    def ruled_since(self, last, sp, band):
        """A rule across the first column between the record above and `band`."""
        if last["pdf_page"] != sp.pdf_page or last["v"] is None:
            return False
        cell = self.page_cells[0]
        u = (cell["u0"] + cell["u1"]) / 2
        here = sum(w.vmid for w in band) / len(band)
        return any(last["v"] < v < here and a - TOL <= u <= b + TOL for v, a, b in self.levels)

    def only_amounts(self, row):
        """A subtotal prints amounts alone, and at least two: MAE A1 boxes
        `3.700.813,79  0,00` under each operator, EURO and Val. Fini Dog.
        both, even at zero. An authorisation line can print its customs value
        alone (`34.299,20` under Val. Fini Dog.): that is a record, and read
        as a subtotal it cut its operator in two."""
        filled = [(i, t) for i, t in enumerate(row) if t]
        # A count too (B4's area lines: `22 | 37.468.488,89`).
        return (len(filled) >= 2
                and all(self.order[i].type in ("amount", "number") for i, _t in filled))

    def last(self):
        rows = [r for r in self.result.rows if r["kind"] != "group"]
        return rows[-1] if rows else None

    def emit(self, sp, kind, row, group=None):
        row, carried = self.carry(sp, kind, list(row) if row else [])
        self.row_ord += 1
        flag, self.no_movement_flag = getattr(self, "no_movement_flag", None), None
        # The page's columns, for the row's cells' fill (T15).
        box = {"columns": [(c["u0"], c["u1"]) for c in self.page_cells]} if self.spec.colours else {}
        self.result.rows.append({
            **box,
            **({"notes": [flag]} if flag else {}),
            "carried": carried,
            "v": getattr(self, "v_now", None),
            "pdf_page": sp.pdf_page, "printed_page": sp.printed_page,
            "row_ord": self.row_ord, "kind": kind, "group": group,
            "cells": list(row) if row else [""] * len(self.order),
            "order": self.order, "year_of": self.year_of,
            "source_file": sp.doc.name.split("/")[-1],
        })


    def first_of_page(self, sp):
        """No data row read on this page yet."""
        return not any(r["kind"] == "data" and r["pdf_page"] == sp.pdf_page
                       and r["source_file"] == sp.doc.name.split("/")[-1]
                       for r in self.result.rows[-60:])

    def carry(self, sp, kind, row):
        """A `carry` column's text, printed on a group's first row only (MEF II
        `Ditta`), filled into the rows under it. The group's subtotal names
        it (`<name> Totale`): a different name is an issue, never overwritten.
        Returns the row and the indices filled in, not printed."""
        carried = set()
        if kind == "data":
            # A new licence carries no movement of the one above (N1 59652's
            # `Senza movimentazioni` under 59651's IM).
            openers = {c.of for c in self.spec.units if c.of}
            j = next((j for j, col in enumerate(self.order or []) if j < len(row) and row[j]
                      and col.key in openers and col.type != "carry"), None)
            for k in range(j + 1, len(self.order)) if j is not None else ():
                self.carried.pop(k, None)
        for i, col in enumerate(self.order or []):
            if col.type != "carry" or i >= len(row):
                continue
            if kind == "data":
                head = self.__dict__.get("carry_prefix", {}).pop(i, "")
                if head:                # a name's first line, printed above (MAE P1)
                    row[i] = f"{head} {row[i]}".strip()
                if row[i] and row[i] == self.carried.get(i) and self.first_of_page(sp):
                    carried.add(i)      # printed again atop a page (O1 p188): no new unit
                elif row[i]:
                    if row[i] != self.carried.get(i):
                        # A new operator carries no movement of the one above
                        # (MAE P1 GT5: IVECO's `nessuna movimentazione` after
                        # FIMAC IM); one printed again atop a page does (O1 p188).
                        for j in range(i + 1, len(self.order)):
                            self.carried.pop(j, None)
                    self.carried[i] = row[i]
                elif i in self.carried:
                    row[i] = self.carried[i]
                    carried.add(i)
            elif kind in ("subtotal", "total"):
                named = SUBTOTAL_TAIL.match(row[i]) if kind == "subtotal" else None
                if named and not same_name(self.carried.get(i, named.group(1)), named.group(1)):
                    self.result.issues.append(
                        (sp.pdf_page, "carry", f"{col.key} {self.carried[i]!r} carried "
                                               f"into a group closed by {row[i]!r}"))
                self.carried.pop(i, None)
        return row, carried


class Refused(Exception):
    """The table cannot be read as agreed: its header does not match."""


def one_currency(result):
    """A second, empty amount box under a record prints its currency again
    (2022 MAE E `EUR EUR`): the record's currency is that one."""
    for row in result.rows:
        for i, col in enumerate(row["order"]):
            if col.key == "valuta" and (m := re.fullmatch(r"([A-Z]{3})(?: \1)+", row["cells"][i])):
                row["cells"][i] = m.group(1)


def read_table(year, key, spec=None, root=".", pages=None):
    """`pages` (SourcePage list) instead of the table index: the tests read
    the sources directly, since `Out/` is not in git."""
    rules.use(year)
    spec = spec or specs(year)[key]
    pages = list(pages if pages is not None else source.table_pages(year, key, root))
    own = _edition(year, "READERS", {}).get(key)
    if own:
        return globals()[own](year, key, spec, pages)
    for marked, read in ((lambda c: c.event, read_list), (lambda c: c.scales, read_year_cells),
                         (lambda c: c.under, read_stacked),
                         (lambda c: c.prints_text, read_side_by_side),
                         (lambda c: c.type == "anno", read_transposed)):
        if any(marked(c) for c in spec.columns):
            return read(year, key, spec, pages)
    reader = Reader(year, key, spec)
    for sp in pages:
        reader.read_page(sp)
    summaries_under(reader.result, spec)
    boxed_total(reader.result, spec)
    if rules.on("total_label_in_first_column"):
        label_beside(reader.result)
    if key in _edition(year, "HALVES", ()):
        join_halves(reader.result)
    if rules.on("currency_printed_twice"):
        one_currency(reader.result)
    stacked_up(reader.result, getattr(reader, "stacked", None))
    licences_before(reader.result)
    if spec.link:
        link_items(reader.result, spec)
    if spec.colours:
        from_colours(reader.result, spec, pages)
    set_units(reader.result, spec)
    return reader.result


def join_halves(result):
    """One record printed on two levels less than a line apart (2023 F1 p791,
    the amount over its item): two rows filling no cell in common are one."""
    rows = []
    for row in result.rows:
        prev = rows[-1] if rows else None
        if (prev and prev["kind"] == row["kind"] == "data" and prev["pdf_page"] == row["pdf_page"]
                and prev.get("v") and row.get("v") and abs(row["v"] - prev["v"]) < 6
                and not any(a and b for a, b in zip(prev["cells"], row["cells"]))):
            prev["cells"] = [a or b for a, b in zip(prev["cells"], row["cells"])]
        else:
            rows.append(row)
    result.rows[:] = rows


LABELLED_FIGURE = re.compile(r"(Totale\s*:)\s+([\d.,]+)")


def label_beside(result):
    """A total's label boxed inside its first figure's column (2023 A3 `Totale
    :` | `2.101`): the label goes to the empty column before it."""
    for row in result.rows:
        if row["kind"] != "total":
            continue
        for i in range(1, len(row["cells"])):
            m = LABELLED_FIGURE.fullmatch(row["cells"][i] or "")
            if m and not row["cells"][i - 1]:
                row["cells"][i - 1], row["cells"][i] = m.group(1), m.group(2)


def read_transposed(year, key, spec, pages):
    """A table printing a year per column and a measure per row (MAE T9: each
    cell a value and its unit, `261,76 Mio €`): one row per year, `anno` its
    year, each measure from the printed row whose cells end with that column's
    agreed label (its unit). The header must be the agreed year labels."""
    result = Result(key)
    anno = next(c for c in spec.printed if c.type == "anno")
    measures = [c for c in spec.printed if c is not anno]
    row_ord = 0
    for sp in pages:
        frame, words = page_words(sp)
        header = geo.grid_header(sp, words, frame, is_label=gra.is_label_row)
        if not header:
            result.pages["cover"] = result.pages.get("cover", 0) + 1
            continue
        cells = header["cells"]
        labels = [gra.normalise_text(c["text"]) for c in cells]
        overs = [gra.normalise_text(c.get("over", "")) for c in cells]
        if rules.on("two_columns_per_year") \
                and all(fold(x, year) in [fold(a, year) for a in anno.labels] for x in overs):
            rows = _year_pairs_down(sp, words, header, overs, labels, measures, result)
            result.pages["header"] = result.pages.get("header", 0) + 1
            result.labels, result.columns = overs[::2], spec.printed
            for when, values in rows:
                row_ord += 1
                result.rows.append(_year_row(sp, row_ord, "data", spec,
                                             [when] + [values.get(m.key, "") for m in measures]))
            continue
        if not all(fold(x, year) in [fold(a, year) for a in anno.labels] for x in labels):
            raise Refused(f"printed {labels}, agreed {anno.labels}")
        result.pages["header"] = result.pages.get("header", 0) + 1
        result.labels, result.columns = labels, spec.printed
        per = {}
        for band in geo.row_bands([w for w in words if w.vmid > header["v1"] and w.text.strip()]):
            row = [gra.normalise_text(t) for t in geo.cell_matrix([band], cells)[0]]
            for m in measures:
                unit = fold(m.labels[0], year)
                if row and all(fold(t, year).endswith(unit) for t in row if t) and any(row):
                    per[m.key] = [t[:len(t) - len(m.labels[0])].strip() if t else "" for t in row]
                    break
            else:
                text = " ".join(t for t in row if t)
                if text:
                    result.issues.append((sp.pdf_page, "outside", f"line {text[:60]!r}: no measure"))
        for j, label in enumerate(labels):
            row_ord += 1
            result.rows.append({
                "carried": set(), "pdf_page": sp.pdf_page, "printed_page": sp.printed_page,
                "row_ord": row_ord, "kind": "data", "group": None,
                "cells": [YEAR.search(label).group()] + [per.get(m.key, [""] * len(labels))[j]
                                                         for m in measures],
                "order": spec.printed, "year_of": {},
                "source_file": sp.doc.name.split("/")[-1]})
    return result


def _year_row(sp, row_ord, kind, spec, cells):
    return {"carried": set(), "pdf_page": sp.pdf_page, "printed_page": sp.printed_page,
            "row_ord": row_ord, "kind": kind, "group": None, "cells": cells,
            "order": spec.printed, "year_of": {}, "source_file": sp.doc.name.split("/")[-1]}


def _year_pairs_down(sp, words, header, overs, labels, measures, result):
    """[(year, {measure: text})] of a transposed table with two columns to a
    year (2023 T9): a measure is the one labelling the column, or the unit
    printed beside it (`239 | autorizzazioni`)."""
    named = {fold(m.labels[-1], result.key): m.key for m in measures}
    out = [(YEAR.search(over).group(), {}) for over in overs[::2]]
    body = [w for w in words if w.vmid > header["v1"] and w.text.strip()]
    for band in geo.row_bands(body):
        row = [gra.normalise_text(t) for t in geo.cell_matrix([band], header["cells"])[0]]
        for j, (_when, values) in enumerate(out):
            left, right = row[2 * j], row[2 * j + 1]
            unit = named.get(fold(right, result.key))
            if unit:
                values[unit] = left
                continue
            for text, label in ((left, labels[2 * j]), (right, labels[2 * j + 1])):
                key = named.get(fold(label, result.key))
                if key and text:
                    values[key] = text
                elif text:
                    result.issues.append((sp.pdf_page, "outside", f"{text!r}: no measure"))
    return out


def read_year_pairs(year, key, spec, pages):
    """Blocks of years side by side, each with its measures, one block of rows
    under another (2023 T21): a row per label and year."""
    result = Result(key)
    measures = [c for c in spec.printed if c.type in ("number", "amount")]
    row_ord = 0
    for sp in pages:
        _frame, words = page_words(sp)
        years, blocks, printed = [], [], []
        for band in geo.row_bands([w for w in words if w.text.strip()]):
            tokens = " ".join(w.text.strip() for w in sorted(band, key=lambda w: w.u0)).split()
            text = " ".join(tokens)
            if re.fullmatch(r"(Anno (19|20)\d\d ?)+", text):
                years = YEAR.findall(text) and [m.group() for m in YEAR.finditer(text)]
                blocks.append((years, []))
                continue
            if not blocks:
                continue                            # the caption
            if text.startswith("TIPOLOGIA"):
                # Each year's labels, as printed and as agreed.
                for labels in itertools.product(*(m.labels for m in measures)):
                    if fold(text, year) == fold(" ".join(
                            ["TIPOLOGIA"] + list(labels) * len(years)), year):
                        printed = list(labels)
                        break
                else:
                    raise Refused(f"printed {text!r}, agreed {[m.labels for m in measures]}")
                continue
            n = len(years) * len(measures)
            values, label = tokens[-n:], " ".join(tokens[:-n])
            if len(tokens) > n and all(gra.parse_number(v) is not None for v in values):
                blocks[-1][1].append((label, values))
            elif not STAMP.search(text):
                result.issues.append((sp.pdf_page, "outside", f"line {text[:60]!r}"))
        for years, rows in blocks:
            for i, when in enumerate(years):
                for label, values in rows:
                    row_ord += 1
                    cells = [when, label] + values[i * len(measures):(i + 1) * len(measures)]
                    kind = "total" if TOTAL_LEAD.match(label) else "data"
                    result.rows.append(_year_row(sp, row_ord, kind, spec, cells))
        if blocks:
            result.pages["header"] = result.pages.get("header", 0) + 1
            result.labels = ["", "TIPOLOGIA"] + printed
            result.columns = spec.printed
    return result


DOUBLE_WALL = 4.0         # two rules this close are one wall drawn double (T14.2)
SCALES = {"K": 1000, "mln": 1000000, "Mio": 1000000, "Mrd": 1000000000,
          "mdi": 1000000000}
RANK = re.compile(r"\(\s*(\d+)\s*\)")


def read_year_cells(year, key, spec, pages):
    """A table printing under each year a value, its unit and a rank, no label
    each and no wall between them (MAE T6: `2,591 Mrd (1)`). The years are a
    line of the agreed year labels; a word belongs to the year whose label is
    nearest, and is its value, unit or rank by shape. Left of the first year:
    the fixed columns, a number then text (`1 KUWAIT`). A word of no known
    shape, or a year cell missing a part, is an issue (but a zero alone:
    nothing that year, so no unit and no rank): nothing is guessed."""
    result = Result(key)
    printed = spec.printed
    measures = [c for c in printed if c.type == "years"]
    fixed = [c for c in printed if c.type != "years"]
    unit = next(c for c in measures if c.scales)
    rank = next((c for c in measures if c.rank), None)
    value = next(c for c in measures if c.key == unit.scales)
    agreed = [fold(x, year) for x in value.labels]
    row_ord = 0
    for sp in pages:
        frame, words = page_words(sp)
        bands = geo.row_bands([w for w in words if w.text.strip()])
        head = next((i for i, b in enumerate(bands)
                     if len(b) == len(agreed) and all(YEAR.fullmatch(w.text.strip()) for w in b)), None)
        if head is None:
            result.pages["cover"] = result.pages.get("cover", 0) + 1
            continue
        years = sorted(bands[head], key=lambda w: w.u0)
        labels = [w.text.strip() for w in years]
        if sorted(fold(x, year) for x in labels) != sorted(agreed):
            raise Refused(f"printed {labels}, agreed {value.labels}")
        result.pages["header"] = result.pages.get("header", 0) + 1
        result.labels, result.columns = [""] * len(fixed) + labels, printed
        mids = [(w.u0 + w.u1) / 2 for w in years]
        step = min(b - a for a, b in zip(mids, mids[1:]))
        left = mids[0] - step / 2
        # A ranking may print no position numbers at all (2023 T6).
        numbered = not rules.on("unnumbered_ranking") or any(min(b, key=lambda w: w.u0).text.strip().isdigit()
                       for b in bands[head + 1:])
        if sp.clip and rules.on("legend_outside_cut"):
            # A legend the cut left just outside it is the table's all the same.
            _, whole = page_words(source.SourcePage(sp.doc, sp.pdf_page, sp.printed_page), frame)
            for band in geo.row_bands([w for w in whole if w.text.strip()]):
                text = " ".join(w.text.strip() for w in sorted(band, key=lambda w: w.u0))
                if text.startswith("Legenda") and not any(is_note(" ".join(
                        w.text.strip() for w in b)) and "Legenda" in b[0].text for b in bands):
                    result.notes.append((sp.pdf_page, sp.printed_page, gra.normalise_text(text)))
        for band in bands[head + 1:]:
            band = sorted(band, key=lambda w: w.u0)
            text = " ".join(w.text.strip() for w in band)
            if STAMP.search(text):
                continue
            if is_note(text):
                result.notes.append((sp.pdf_page, sp.printed_page, gra.normalise_text(text)))
                continue
            stub = [w.text.strip() for w in band if (w.u0 + w.u1) / 2 < left]
            if stub and not numbered and len(stub) < len(band):
                stub.insert(0, "")
            if not stub or not (stub[0].isdigit() or not numbered):
                result.issues.append((sp.pdf_page, "outside", f"line {text[:60]!r}"))
                continue
            row_ord += 1
            cells, year_of = [stub[0], gra.normalise_text(" ".join(stub[1:]))], {}
            order = list(fixed)
            for j, (label, mid) in enumerate(zip(labels, mids)):
                mine = [w.text.strip() for w in band if (w.u0 + w.u1) / 2 >= left
                        and min(range(len(mids)), key=lambda k: abs(mids[k] - (w.u0 + w.u1) / 2)) == j]
                part = {}
                for t in mine:
                    # The row's position, printed after the first year's value
                    # with no brackets (2022 T6 `598,2 mln 1`).
                    if (rules.on("position_after_first_year") and j == 0 and t.isdigit()
                            and value.key in part and not cells[0]):
                        cells[0] = t
                        continue
                    kind = (unit if (t == "mdi" and rules.on("position_after_first_year")) or t in SCALES and (t != "mln" or rules.on("mln_unit")) else rank if rank and RANK.fullmatch(t)
                            else value if gra.parse_number(t) is not None else None)
                    if kind is None or kind.key in part:
                        result.issues.append((sp.pdf_page, "outside", f"{label} {t!r}"))
                        continue
                    part[kind.key] = t
                # A zero alone: nothing exported that year, no unit, no rank (T6 `0,0`).
                alone = list(part) == [value.key] and gra.parse_number(part[value.key]) == 0
                if part and len(part) < len(measures) - (
                        rules.on("position_after_first_year") and j == 0) and not alone:
                    result.issues.append((sp.pdf_page, "outside", f"{label}: {' '.join(mine)!r} "
                                          "is not value, unit and rank"))
                for m in measures:
                    year_of[len(cells)] = int(YEAR.search(label).group())
                    cells.append(part.get(m.key, ""))
                    order.append(m)
            result.rows.append({
                "carried": set(), "pdf_page": sp.pdf_page, "printed_page": sp.printed_page,
                "row_ord": row_ord, "kind": "data", "group": None, "cells": cells,
                "order": order, "year_of": year_of, "source_file": sp.doc.name.split("/")[-1]})
    return result


def read_side_by_side(year, key, spec, pages):
    """A table printing its years side by side, each year a table of its own
    (MAE T14.1: each year's top 15 operators, a year's `Operatore` its own).
    Each half is the agreed columns between the drawn walls (a double rule one
    wall): the first fixed column (the rank, unlabelled), then the year's
    measures under their labels. In a half, a line with figures is a record;
    a line with text only is part of the nearest record's name (`FABBRICA
    D'ARMI PIETRO BERETTA` / `S.p.A.`); a rank printed alone (centred in its
    cell) is the nearest record's. The k-th records of the halves are row k,
    their ranks the same. A line whose label is an agreed summary line is that
    line, each half's figures under its year."""
    result = Result(key)
    printed = spec.printed
    rank, measures = printed[0], printed[1:]
    text_col = next(c for c in measures if c.prints_text)
    per = 1 + len(measures)
    row_ord = 0
    for sp in pages:
        frame, words = page_words(sp)
        words = [w for w in words if w.text.strip()]
        bands = geo.row_bands(words)
        years_at = next((i for i, b in enumerate(bands)
                         if b and all(re.fullmatch(r"Anno\s+(?:19|20)\d{2}", w.text.strip()) for w in b)),
                        None)
        if years_at is None:
            result.pages["cover"] = result.pages.get("cover", 0) + 1
            continue
        heads = sorted(bands[years_at], key=lambda w: w.u0)
        labels = sorted(bands[years_at + 1], key=lambda w: w.u0)
        walls, _levels = _rules(sp, frame)
        us = sorted(u for u, _a, _b in walls)
        merged = []
        for u in us:
            if merged and u - merged[-1][-1] <= DOUBLE_WALL:
                merged[-1].append(u)
            else:
                merged.append([u])
        us = [sum(g) / len(g) for g in merged]
        lo = max((u for u in us if u < labels[0].u0), default=None)
        hi = min((u for u in us if u > labels[-1].u1), default=None)
        inner = [u for u in us if lo is not None and hi is not None and lo <= u <= hi]
        if len(inner) != per * len(heads):
            raise Refused(f"p{sp.pdf_page}: {len(inner)} walls, {per * len(heads)} agreed")
        edges = [-float("inf")] + inner
        def column(w):
            mid = (w.u0 + w.u1) / 2
            return next((j for j in range(len(edges) - 1) if edges[j] <= mid < edges[j + 1]), None)
        # The header: each half's labels in its measures' columns.
        printed_labels = [""] * (len(edges) - 1)
        for w in labels:
            j = column(w)
            if j is not None:
                printed_labels[j] = gra.normalise_text(f"{printed_labels[j]} {w.text}")
        for h in range(len(heads)):
            for k, m in enumerate(measures):
                got = printed_labels[h * per + 1 + k]
                if fold(got, year) not in [fold(x, year) for x in m.labels]:
                    raise Refused(f"printed {printed_labels}, agreed "
                                  f"{[m.labels[0] for m in measures]}")
        years = [int(YEAR.search(w.text).group()) for w in heads]
        result.pages["header"] = result.pages.get("header", 0) + 1
        result.labels, result.columns = printed_labels, printed
        halves = [{"records": [], "ranks": [], "names": []} for _ in heads]
        lines = []
        for band in bands[years_at + 2:]:
            text = " ".join(w.text.strip() for w in sorted(band, key=lambda w: w.u0))
            if STAMP.search(text):
                continue
            if is_note(text):
                result.notes.append((sp.pdf_page, sp.printed_page, gra.normalise_text(text)))
                continue
            v = sum(w.vmid for w in band) / len(band)
            cells = [""] * (len(edges) - 1)
            for w in sorted(band, key=lambda w: w.u0):
                j = column(w)
                if j is None:
                    result.issues.append((sp.pdf_page, "outside", f"{w.text.strip()!r}"))
                    continue
                cells[j] = gra.normalise_text(f"{cells[j]} {w.text}")
            label = next((c for c in cells if c), "")
            if any(rx.match(label) for rx, _e in spec.totals) or TOTAL_LEAD.match(label):
                lines.append(cells)
                continue
            for h, half in enumerate(halves):
                mine = cells[h * per:(h + 1) * per]
                figures = [t for t, m in zip(mine[1:], measures) if t and not m.prints_text]
                if figures:
                    half["records"].append({"v": v, "cells": mine})
                elif mine[0] and not any(mine[1:]):
                    half["ranks"].append((v, mine[0]))
                elif any(mine[1:]):
                    half["names"].append((v, mine))
        for h, half in enumerate(halves):
            recs = half["records"]
            if not recs:
                continue
            nearest = lambda v: min(recs, key=lambda r: abs(r["v"] - v))  # noqa: E731
            at = 1 + measures.index(text_col)
            for v, mine in half["names"]:
                rec = nearest(v)
                name, other = mine[at], [t for k, t in enumerate(mine[1:], 1) if t and k != at]
                if other:
                    result.issues.append((sp.pdf_page, "outside", f"{' '.join(mine)!r}"))
                    continue
                before = v < rec["v"]
                rec["cells"][at] = gra.normalise_text(
                    f"{name} {rec['cells'][at]}" if before else f"{rec['cells'][at]} {name}")
            for v, r in half["ranks"]:
                rec = nearest(v)
                if rec["cells"][0]:
                    result.issues.append((sp.pdf_page, "outside", f"rank {r!r}: its record has one"))
                else:
                    rec["cells"][0] = r
        count = max(len(h["records"]) for h in halves)
        for k in range(count):
            recs = [h["records"][k]["cells"] if k < len(h["records"]) else [""] * per for h in halves]
            ranks = {c[0] for c in recs if c[0]}
            if len(ranks) != 1:
                result.issues.append((sp.pdf_page, "rank", f"record {k + 1}: ranks {sorted(ranks)}"))
            row_ord += 1
            result.rows.append(_side_row(sp, row_ord, "data", [min(ranks, default="")], recs,
                                         rank, measures, years))
        for cells in lines:
            label = next(c for c in cells if c)
            recs = [cells[h * per:(h + 1) * per] for h in range(len(heads))]
            for c in recs:              # the label, printed in each half, stored once
                for j, t in enumerate(c):
                    if t == label:
                        c[j] = ""
            row_ord += 1
            kind = "total" if TOTAL_LEAD.match(label) else "line"
            result.rows.append(_side_row(sp, row_ord, kind, [label], recs, rank, measures, years))
    return result


def _on_line(band, above):
    """The amounts of `band` whose share `(pari a ... %)` is already read above,
    on their baseline (within 1 pt) and to their right: one line, cut in two
    because a taller word higher up opened the band (MAE H2 p967,
    `564.961.747,15` in larger type than its share)."""
    return [w for w in band if AMOUNT_WORD.search(w.text) and any(
        x.text.lstrip().startswith("(pari a") and x.u0 >= w.u1
        and abs(w.v0 - x.v0) <= 1.0 for x in above)]


def _walls_merged(sp, frame):
    """The page's walls as positions, a double rule one wall."""
    walls, levels = _rules(sp, frame)
    merged = []
    for u in sorted(u for u, _a, _b in walls):
        if merged and u - merged[-1][-1] <= DOUBLE_WALL:
            merged[-1].append(u)
        else:
            merged.append([u])
    return [sum(g) / len(g) for g in merged], levels


SECTION = re.compile(r"[A-ZÀ-Ù]{4,}")


def read_stacked(year, key, spec, pages):
    """A table whose record prints a value over its count, in one cell (MAE
    T1, `under` in columns.tsv), in sections each repeating the header: a line
    of one capitalised word (`ESPORTAZIONI`) heads a section, its header a
    label per column (the first, the text column's; `Anno 2025`, `Variaz.
    2025/24`). The columns are the walls across the header; a column's
    year is its label's (Y-k for `Variaz. Y/Y-k`). A line with a decimal
    value opens a record; the line under it with whole values is its count.
    The text column's lines, between two rules drawn across the table, are
    the nearest record's label. A `-` before a figure is its sign."""
    result = Result(key)
    printed = [c for c in spec.printed if c.type != "group"]
    stub = printed[0]
    tops = [c for c in printed[1:] if not c.under]
    below = {c.under: c for c in printed if c.under}
    row_ord, section = 0, None
    for sp in pages:
        frame, words = page_words(sp)
        bands = [b for b in geo.row_bands([w for w in words if w.text.strip()])
                 if not STAMP.search(" ".join(w.text for w in b))]
        us, levels = _walls_merged(sp, frame)
        width = max((b - a for _v, a, b in levels), default=0)
        across = sorted(v for v, a, b in levels if b - a >= width - 2 * DOUBLE_WALL)
        heads = [i for i, b in enumerate(bands)
                 if fold(" ".join(w.text for w in sorted(b, key=lambda w: w.u0)), year)
                 .startswith(fold(stub.labels[0], year))]
        if not heads:
            result.pages["cover"] = result.pages.get("cover", 0) + 1
            continue
        result.pages["header"] = result.pages.get("header", 0) + len(heads)
        lo, hi = min(across), max(across)
        edges = [u for u in us if min(a for _v, a, _b in levels) - DOUBLE_WALL <= u
                 <= max(b for _v, _a, b in levels) + DOUBLE_WALL]
        def column(w):
            mid = (w.u0 + w.u1) / 2
            return next((j for j in range(len(edges) - 1) if edges[j] <= mid < edges[j + 1]), None)
        def cells_of(band):
            out = [[] for _ in range(len(edges) - 1)]
            for w in sorted(band, key=lambda w: w.u0):
                j = column(w)
                if j is not None:
                    out[j].append(w.text.strip())
            # A sign printed apart from its figure (`-` `20,34%`).
            return [re.sub(r"^-\s+(?=\d)", "-", gra.normalise_text(" ".join(t))) for t in out]
        if not lo <= min(b[0].vmid for b in bands[heads[0]:]) or hi is None:
            raise Refused(f"p{sp.pdf_page}: no rule across the table")
        for n, h in enumerate(heads):
            v_head = sum(w.vmid for w in bands[h]) / len(bands[h])
            # The section's title: the line of one capitalised word above the header.
            title = next((i for i in range(h - 1, -1, -1)
                          if SECTION.fullmatch(" ".join(w.text.strip() for w in bands[i]))), None)
            if title is not None:
                section = bands[title][0].text.strip()
            # With no title, the header starts at the rule over it: what is above
            # is the caption (2023 T1 `Tabella 1 / Valore autorizzazioni ...`).
            top = bands[title][0].vmid if title is not None else \
                max((v for v in across if v < v_head and rules.on("sections_in_boxes")),
                    default=-float("inf"))
            floor = min((v for v in across if v > v_head), default=None)
            if floor is None:
                raise Refused(f"p{sp.pdf_page}: header with no rule under it")
            head = [b for b in bands if top < b[0].vmid < floor]
            labels = [""] * (len(edges) - 1)
            for b in sorted(head, key=lambda b: b[0].vmid):
                for j, t in enumerate(cells_of(b)):
                    if t:
                        labels[j] = gra.normalise_text(f"{labels[j]} {t}")
            order, year_of = [], {}
            for j, label in enumerate(labels):
                if j == 0:
                    if fold(label, year) != fold(stub.labels[0], year):
                        raise Refused(f"printed {labels}, agreed {stub.labels}")
                    continue
                m = next(((m, i) for m in tops for i, x in enumerate(m.labels)
                          if fold(x, year) == fold(label, year)), None)
                if m is None:
                    raise Refused(f"printed {labels}, agreed {[c.labels for c in tops]}")
                k = re.search(r"Y(?:-(\d+))?$", m[0].labels[m[1]])
                order.append((j, m[0], int(year) - int(k.group(1) or 0)))
            result.labels, result.columns = labels, printed
            end = heads[n + 1] if n + 1 < len(heads) else len(bands)
            body = [b for b in bands[:end] if b[0].vmid > floor]
            if n + 1 < len(heads) and title is not None:
                nxt = next((i for i in range(heads[n + 1] - 1, h, -1)
                            if SECTION.fullmatch(" ".join(w.text.strip() for w in bands[i]))), None)
                if nxt is not None:
                    body = [b for b in body if b[0].vmid < bands[nxt][0].vmid]
            records, texts = [], []
            for b in body:
                cells = cells_of(b)
                v = sum(w.vmid for w in b) / len(b)
                if cells[0]:
                    texts.append((v, cells[0]))
                figures = [cells[j] for j, _m, _y in order if cells[j]]
                if not figures:
                    continue
                # The values decide, not the variations (`0,27%` on a count line).
                if any("," in cells[j] for j, m, _y in order if not m.prints_text):
                    records.append({"v": [v], "top": cells, "under": None})
                elif records and records[-1]["under"] is None:
                    records[-1]["under"] = cells
                    records[-1]["v"].append(v)
                else:
                    result.issues.append((sp.pdf_page, "outside", f"{' '.join(figures)!r}: no value above"))
            if not records:
                continue
            headings = []
            for v, t in texts:
                box = (max([x for x in across if x <= v], default=-float("inf")),
                       min([x for x in across if x > v], default=float("inf")))
                mine = [r for r in records if box[0] <= sum(r["v"]) / len(r["v"]) < box[1]]
                if not mine and rules.on("sections_in_boxes") and SECTION.fullmatch(t):
                    # A section named in a box of its own (2023 T1).
                    headings.append((v, t))
                    continue
                if not mine:
                    result.issues.append((sp.pdf_page, "outside", f"{t!r}: no record"))
                    continue
                rec = min(mine, key=lambda r: abs(sum(r["v"]) / len(r["v"]) - v))
                rec.setdefault("label", []).append(t)
            for rec in records:
                label = gra.normalise_text(" ".join(rec.get("label", [])))
                cells, row_order, year_of = [label], [stub], {}
                for j, m, y in order:
                    for col, src in ((m, rec["top"]), (below.get(m.key), rec["under"])):
                        if col is None:
                            continue
                        year_of[len(cells)] = y
                        cells.append(src[j] if src else "")
                        row_order.append(col)
                row_ord += 1
                kind = "total" if TOTAL_LEAD.match(label) else "data"
                mid = sum(rec["v"]) / len(rec["v"])
                group = next((t for v, t in sorted(headings, reverse=True) if v < mid), section)
                # Past a heading's box, a total not naming it is over them all.
                if headings and kind == "total" and group and group not in label:
                    group = None
                result.rows.append({
                    "carried": set(), "pdf_page": sp.pdf_page, "printed_page": sp.printed_page,
                    "row_ord": row_ord, "kind": kind, "group": group, "cells": cells,
                    "order": row_order, "year_of": year_of,
                    "source_file": sp.doc.name.split("/")[-1]})
    return result


def _side_row(sp, row_ord, kind, lead, halves, rank, measures, years):
    cells, order, year_of = list(lead), [rank], {}
    for anno, half in zip(years, halves):
        for m, t in zip(measures, half[1:]):
            year_of[len(cells)] = anno
            cells.append(t)
            order.append(m)
    return {"carried": set(), "pdf_page": sp.pdf_page, "printed_page": sp.printed_page,
            "row_ord": row_ord, "kind": kind, "group": None, "cells": cells, "order": order,
            "year_of": year_of, "source_file": sp.doc.name.split("/")[-1]}


def from_colours(result, spec, pages):
    """A column read from the fill of each value's cell (`colour` in
    columns.tsv, MAE T15's `scadute`). The legend prints each label inside a
    swatch; a fill is the label whose swatch is nearest in colour (two shades
    of orange are one), within 0.15 a channel. A fill's row is the one whose
    label the first column prints between the same two rules across the
    table; its year, the column it stands in. The column is added to each data
    row, one cell per year (no fill: 0), `from the cell's colour` in its notes.
    A fill no swatch is near, or in no row, is an issue: nothing guessed."""
    for col in spec.colours:
        found = {}                                  # (pdf page, label, column) -> value
        for sp in pages:
            columns = next((r["columns"] for r in result.rows
                            if r["pdf_page"] == sp.pdf_page and r.get("columns")), None)
            if not columns:
                continue
            frame, words = page_words(sp)
            words = [w for w in words if w.text.strip()]
            boxes = geo.fills(sp, frame)
            legend = {}
            for band in geo.row_bands(words):
                text = gra.normalise_text(" ".join(w.text for w in sorted(band, key=lambda w: w.u0)))
                if text in col.colour:
                    u = sum((w.u0 + w.u1) / 2 for w in band) / len(band)
                    v = sum(w.vmid for w in band) / len(band)
                    legend[text] = next((b for b in boxes if b[0] <= u <= b[2] and b[1] <= v <= b[3]),
                                        None)
            if None in legend.values() or set(legend) != set(col.colour):
                result.issues.append((sp.pdf_page, "colour", f"legend {sorted(legend)}: "
                                      f"agreed {sorted(col.colour)}, each with its swatch"))
                continue
            years = {i for r in result.rows if r["pdf_page"] == sp.pdf_page
                     for i, c in enumerate(r["order"]) if c.type == "years"}
            width = columns[-1][1] - columns[0][0]
            _walls, levels = _rules(sp, frame)
            across = sorted(v for v, a, b in levels if b - a >= 0.9 * width)
            for b in boxes:
                u, v = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
                j = next((j for j, (a, z) in enumerate(columns) if a <= u <= z), None)
                if j not in years or not across or not across[0] < v < across[-1]:
                    continue                        # the header's, the legend's: no value's
                lo = max(x for x in across if x < v)
                hi = min(x for x in across if x > v)
                label = gra.normalise_text(" ".join(
                    w.text for w in sorted(words, key=lambda w: (round(w.vmid), w.u0))
                    if lo < w.vmid < hi and columns[0][0] <= (w.u0 + w.u1) / 2 <= columns[0][1]))
                near = min(legend, key=lambda k: _distance(legend[k][4], b[4]))
                if _distance(legend[near][4], b[4]) > 0.15:
                    result.issues.append((sp.pdf_page, "colour",
                                          f"{label} column {j}: fill {b[4]} no legend names"))
                    continue
                found[(sp.pdf_page, label, j)] = near
        used = set()
        for row in result.rows:
            if row["kind"] != "data" or "columns" not in row:
                continue
            cells, order, year_of = list(row["cells"]), list(row["order"]), dict(row["year_of"])
            for i, c in enumerate(row["order"]):
                if c.type != "years" or i not in row["year_of"]:
                    continue
                where = (row["pdf_page"], row["cells"][0], i)
                meant = col.colour[found[where]] if where in found else None
                used.add(where)
                value = ("0" if meant is None else row["cells"][i]
                         if meant in {x.key for x in spec.columns} else meant)
                year_of[len(cells)] = row["year_of"][i]
                cells.append(value)
                order.append(col)
            row["cells"], row["order"], row["year_of"] = cells, order, year_of
            row.setdefault("notes", []).append(f"{col.key}: from the cell's colour")
        for page, label, j in sorted(set(found) - used):
            result.issues.append((page, "colour", f"{label!r} column {j}: a fill in no row"))


def _distance(a, b):
    return max(abs(x - y) for x, y in zip(a, b))


def stacked_up(result, stacked):
    """A stacked cell's second value printed on the line under the first
    (MAE N1: the licence's date beside its next movement) goes up to the row
    printing the first, when that row has none."""
    if not stacked:
        return
    a, b = stacked
    opener = None
    for r in result.rows:
        if r["kind"] != "data":
            continue
        if r["cells"][a]:
            opener = r
        elif r["cells"][b] and opener is not None and not opener["cells"][b]:
            opener["cells"][b], r["cells"][b] = r["cells"][b], ""


def summaries_under(result, spec):
    """A summary box printed under a value column, its agreed label
    (`totals.tsv`) over its figure (Difesa 3A: `TOTALE AUTORIZZATO NEL 2025
    ...` over 1.651.658.093,82 €). Its label, on several lines, is read into
    the last row's cell: cut off there; the row printing figures only under
    those labels is the summaries', not a record."""
    rows = [r for r in result.rows if r["kind"] in ("data", "line")]
    for r, nxt in zip(rows, rows[1:]):
        pending = {}
        for i, (t, col) in enumerate(zip(r["cells"], r["order"])):
            if not t or col.type not in ("amount", "number"):
                continue
            m = next((m for rx, _e in spec.totals
                      if (m := re.search(rx.pattern.lstrip("^"), t))), None)
            if m:
                pending[i] = t[m.start():]
        filled = {i for i, t in enumerate(nxt["cells"]) if t}
        if not pending or not filled or not filled <= set(pending):
            continue
        for i, label in pending.items():
            r["cells"][i] = r["cells"][i][:len(r["cells"][i]) - len(label)].strip()
        for i in sorted(filled):
            result.totals.append((nxt["pdf_page"], nxt.get("printed_page"), pending[i], nxt["cells"][i]))
        result.rows.remove(nxt)
        if not any(r["cells"]):
            result.rows.remove(r)       # the box's captions alone (2024 3A)


def boxed_total(result, spec):
    """A totals box under a years table, its own year headings over its
    figures (2024 Difesa 3B `TOTALE INCASSO`, p65): the total row."""
    at = [i for i, c in enumerate(spec.printed) if c.type == "years"]
    rows = [r for r in result.rows if r["kind"] == "data"]
    for head, figures in zip(rows, rows[1:]):
        years = [k for k, c in enumerate(head["order"]) if c.type == "years"]
        if (at and years and not head["cells"][0] and not figures["cells"][0]
                and all(YEAR.fullmatch(head["cells"][k]) for k in years)):
            figures["kind"] = "total"
            # The text layer spaces a digit apart (`5 .028.249,35`).
            figures["cells"] = [re.sub(r"(?<=\d) (?=\.\d{3})", "", t) for t in figures["cells"]]
            figures["cells"][0] = "TOTALE INCASSO"
            result.rows.remove(head)


def licences_before(result):
    """MAE N1's `Licenze precedenti` is one cell per licence, its numbers
    set on whatever movement lines they are level with: all on the licence's
    first row."""
    opener = None
    for row in result.rows:
        if row["kind"] != "data":
            opener = None
            continue
        at = {c.key: i for i, c in enumerate(row["order"])}
        if not {"licenza", "licenze_precedenti"} <= set(at):
            return
        number, before = at["licenza"], at["licenze_precedenti"]
        if row["cells"][number]:
            opener = row
        elif opener is not None and row["cells"][before]:
            opener["cells"][before] = f'{opener["cells"][before]} {row["cells"][before]}'.strip()
            row["cells"][before] = ""


def set_units(result, spec):
    """Each `riga_<unit>` named by an opener column (no `link`): the row_ord of
    the last row printing that column (not carried down into it), or opening
    a unit listed before it, or a new group (DECISIONS.md 2026-10-25)."""
    cols = [c for c in spec.units if c.of]
    opened, group = {}, object()
    for r in result.rows:
        if r["kind"] != "data":
            continue
        printed = {col.key for i, (t, col) in enumerate(zip(r["cells"], r["order"]))
                   if t and i not in r.get("carried", ())}
        outer = r["group"] != group
        group = r["group"]
        for c in cols:
            # A new value of a carried column left of the opener opens it too
            # (P2: GT2's `nessuna movimentazione` prints a typology, no movement).
            at = next((i for i, col in enumerate(r["order"]) if col.key == c.of), 0)
            left = any(col.type == "carry" and col.key in printed for col in r["order"][:at])
            if outer or left or c.of in printed or c.key not in opened:
                opened[c.key] = r["row_ord"]
                outer = True
            r.setdefault("units", {})[c.key] = opened[c.key]


LIST_HEADING = re.compile(r"^SOCIET\S*\s+([A-Z]+)\s+(\d{4})\s*\((\d+)\)\s*:?$")
LIST_ITEM = re.compile(r"^(\d+)\.\s*(.*)$")
REGISTER_NO = re.compile(r"^(?:(Nr\.?)\s*)?(\d{5})$")
DATE_WORD = re.compile(r"^\d{2}/\d{2}/\d{4}$")
REASON = "Motivazione:"
TOUCH = 0.5         # pt between two spans of one word


def read_list(year, key, spec, pages):
    """A register list (Difesa A5/2): under a heading `SOCIETA' <WORD> <year>
    (<n>)`, numbered items, each a name (over one or more lines), a register
    number, perhaps a date, perhaps `Motivazione: ...`. No grid: each value is
    known by its shape and taken from the item's lines in page order, never
    the text layer's (it gives p1278's numbers after the last reason). The
    heading's WORD names the `event` column the date fills; with no date
    printed, the edition's year (implied, flagged). The count in the heading
    is checked (`totals.tsv`); a gap in the numbering is an issue."""
    result = Result(key)
    order = spec.printed
    by_event = {c.event: c for c in order if c.event}
    label_of = {lab.lower(): c.key for c in order for lab in c.labels if lab}
    seen_labels = {}
    event, number, row_ord, item = None, 0, 0, None

    def close():
        if item is None:
            return
        name, reason, code, date, sp = (item[k] for k in ("name", "reason", "code", "date",
                                                            "sp"))
        cells = {"denominazione": re.sub(r"\s+Nr\.?$", "", " ".join(name)), "motivazione": " ".join(reason),
                 "numero_iscrizione": code or ""}
        row = {"kind": "data", "group": None, "carried": [], "order": order,
               "year_of": {}, "row_ord": item["row_ord"], "pdf_page": sp.pdf_page,
               "printed_page": sp.printed_page, "source_file": sp.doc.name.split("/")[-1]}
        col = by_event[event]
        cells[col.key] = date or ""
        if not date:
            row["implied"] = {col.key: str(year)}
            row["notes"] = [f"{col.key}: no date printed, the edition's year"]
        row["cells"] = [cells.get(c.key, "") for c in order]
        result.rows.append(row)

    for sp in pages:
        scanned = ocr.lines(year, sp.doc.name, sp.pdf_page)
        if scanned is None:
            _frame, words = page_words(sp)
        else:                   # read by OCR: no two words touch
            result.pages["ocr"] = result.pages.get("ocr", 0) + 1
            # The digital signature under a list is the scan's, not the list's.
            signed = min((y - 3 for _x, y, t in scanned if t.startswith("Digitally")),
                         default=float("inf"))
            words = [geo.Word(t, x, x + 2, y - 4, y + 4, 10, False, "ocr", False)
                     for x, y, t in scanned if t and y < signed]
        started = False
        for band in geo.row_bands(words):
            band = [w for w in sorted(band, key=lambda w: w.u0) if w.text.strip()]
            text = " ".join(w.text.strip() for w in band)
            if not text:
                continue
            if scanned is not None:
                if text.startswith("Digitally"):
                    break                       # the scan's signature, under the list
                if item is None and text.startswith("Società "):
                    seen_labels.update({"denominazione": "Società", "numero_iscrizione": "N° Iscr.",
                                        "data_cancellazione": "Data Canc."})
                    continue
            heading = LIST_HEADING.match(text)
            first = LIST_ITEM.match(band[0].text.strip())
            if heading:
                close()
                item, number = None, 0
                event = heading.group(1)
                if event not in by_event:
                    raise Refused(f"list `{text}`: no `event {event}` column in columns.tsv")
                result.totals.append((sp.pdf_page, sp.printed_page,
                                      f"SOCIETA' {event} {heading.group(2)}", heading.group(3)))
                started = True
                continue
            # A reason that opens the next page, under the page's furniture.
            if (not started and item and not item["reason"] and text.startswith(REASON)
                    and rules.on("list_reason_over_pages")):
                started = True
            if not started and not (first and event):
                # Above the list: its caption before the first item, furniture after.
                if row_ord == 0 and not RUNNING_HEAD.search(text) and not STAMP.search(text):
                    result.caption.append(" ".join(text.split()))
                continue
            started = True
            labels = [label_of.get(w.text.strip().lower()) for w in band]
            if all(labels):
                seen_labels.update({k: w.text.strip() for k, w in zip(labels, band)})
                continue
            if first:
                close()
                n = int(first.group(1))
                if n != number + 1:
                    result.issues.append((sp.pdf_page, "list", f"item {n} after {number}"))
                number = n
                row_ord += 1
                item = {"name": [], "reason": [], "code": None, "date": None, "sp": sp,
                        "row_ord": row_ord, "in_reason": False}
                band = band[1:]
                if first.group(2).strip():          # `13. VULKAN ...` as one word
                    item["name"].append(first.group(2).strip())
            if item is None:
                result.issues.append((sp.pdf_page, "list", f"line {text[:60]!r} outside an item"))
                continue
            prev = None
            for w in band:
                t = " ".join(w.text.split())
                # Two spans that touch are one word (p1276: bold `S.r.l`, then `.`).
                touching = prev is not None and w.u0 - prev.u1 < TOUCH and not w.text[:1].isspace()
                prev = w
                if (m := REGISTER_NO.match(t)) and item["code"] is None:
                    item["code"] = m.group(2)
                    if m.group(1):
                        seen_labels.setdefault("numero_iscrizione", m.group(1))
                elif DATE_WORD.match(t) and item["date"] is None:
                    item["date"] = t
                elif t.startswith(REASON):
                    item["in_reason"] = True
                    seen_labels.setdefault("motivazione", REASON.rstrip(":"))
                    if t[len(REASON):].strip():
                        item["reason"].append(t[len(REASON):].strip())
                elif t:
                    words = item["reason" if item["in_reason"] else "name"]
                    if touching and words:
                        words[-1] += t
                    else:
                        words.append(t)
        result.pages[("header" if started else "cover")] = \
            result.pages.get("header" if started else "cover", 0) + 1
    close()
    result.labels = [seen_labels.get(c.key, "") for c in order]
    result.columns = list(order)
    return result


def link_items(result, spec):
    """Each item's amount, by the table's `link` rule (columns.tsv): sets
    `link` (the amount row's `row_ord`) on every item it can decide, `unit`
    (the opener row's `row_ord`) on every row, and
    moves a wrapped description off an amount line to the item above.
    Two conventions of the maintainer (2026-10-21) set more: an amount with
    no item of its own, in a unit of more amounts than items, gets the item
    above's description (`copied`: column indices, `notes`: the row's flag);
    an item in a unit with no amount gets an amount of 0 (`implied`)."""
    amount, item, opener = spec.link.link
    # The item's side of the line: its text columns from <item> on (A1: Unita'
    # Misura, Materiale). Valuta is the amount's, and stays with it.
    side = [c.key for c in spec.printed]
    side = side[side.index(item):]
    text = [c.key for c in spec.printed if c.type in TEXT_TYPES and c.key in side]
    described = [c.key for c in spec.printed if c.type in TEXT_TYPES | {"code"} and c.key in side]
    units, unit, group = [], None, object()
    for r in result.rows:
        if r["kind"] != "data":
            continue
        if unit is None or _cell(r, opener) or r["group"] != group:
            unit = []
            units.append(unit)
        group = r["group"]
        r["unit"] = unit[0]["row_ord"] if unit else r["row_ord"]
        unit.append(r)
    for unit in units:
        items = [r for r in unit if _cell(r, item)]
        amounts = [r for r in unit if _cell(r, amount)]
        for r in amounts:
            if _cell(r, item):
                continue
            above = [x for x in items if x["row_ord"] < r["row_ord"]]
            for i, col in enumerate(r["order"]):
                if col.key in text and r["cells"][i]:
                    if not above:
                        result.issues.append((r["pdf_page"], "link", f"{col.key} "
                                              f"{r['cells'][i]!r} on an amount line, no item above"))
                        continue
                    above[-1]["cells"][i] = f"{above[-1]['cells'][i]} {r['cells'][i]}".strip()
                    r["cells"][i] = ""
        where = f"{unit[0]['group'] or ''} {_cell(unit[0], opener)}".strip()
        if not items:
            result.issues.append((unit[0]["pdf_page"], "link",
                                  f"{where}: {len(amounts)} amounts, no item"))
            continue
        if not amounts:
            # LEONARDO p260: a dated item, its amount boxes printed empty.
            for x in items:
                x["link"] = x["row_ord"]
                x["implied"] = {amount: "0"}
                x.setdefault("notes", []).append(
                    f"{amount} 0: amount boxes printed empty (maintainer, 2026-10-21)")
            continue
        if len(amounts) > len(items):
            # FABARM p142: one item, a second amount box on a line of its own.
            for a in amounts:
                if _cell(a, item):
                    continue
                above = [x for x in items if x["row_ord"] < a["row_ord"]]
                if not above:
                    continue
                src, a["copied"] = above[-1], []
                for i, col in enumerate(a["order"]):
                    if col.key in described and not a["cells"][i] and _cell(src, col.key):
                        a["cells"][i] = _cell(src, col.key)
                        a["copied"].append(i)
                a.setdefault("notes", []).append(
                    f"copied from row {src['row_ord']}: "
                    + ", ".join(a["order"][i].key for i in a["copied"]))
            items = [r for r in unit if _cell(r, item) or r.get("copied")]
        if len(amounts) > len(items):
            result.issues.append((unit[0]["pdf_page"], "link",
                                  f"{where}: {len(amounts)} amounts, {len(items)} items"))
            continue
        if len(amounts) == len(items):
            for a, x in zip(amounts, items):
                x["link"] = a["row_ord"]
            continue
        for x in items:
            cover = [a for a in amounts if a["row_ord"] <= x["row_ord"]]
            if cover:
                x["link"] = cover[-1]["row_ord"]
            else:
                result.issues.append((x["pdf_page"], "link",
                                      f"{where}: item {_cell(x, item)} above the first amount"))
        covered = {x.get("link") for x in items}
        for a in amounts:
            if a["row_ord"] not in covered:
                result.issues.append((a["pdf_page"], "link",
                                      f"{where}: amount {_cell(a, amount)} covers no item"))


# --------------------------------------------------------------------------
# values
# --------------------------------------------------------------------------


def parse(col_type, raw):
    """(value, problem) for one printed cell of a column type; never a guess."""
    raw = raw or ""
    if raw == "":
        return None, None
    if col_type in ("text", "code", "group", "carry", "block"):
        return raw, ("undecoded" if glyphs.undecoded(raw) else None)
    if col_type in ("amount", "number", "years"):
        # `€ -`: a dash under its currency sign, 0 (MAE N-P's closing lines; maintainer)
        if raw in gra.DASHES or re.sub(r"^[€$£]\s*", "", raw) in gra.DASHES:
            return None, None
        # A digit set apart from the rest of its figure (2024 Difesa 3B p65
        # `5 .028.249,35 €`): no figure starts with a point.
        # Or its first digit (2024 MAE O2 `€ 3 76.933.486,32`).
        value = gra.parse_number(re.sub(r"^([€$£]?\s*-?\d)\s+(?=\d{1,2}\.\d{3})", r"\1",
                                        re.sub(r"(?<=\d)\s+(?=\.\d{3})", "", raw)))
        return value, (None if value is not None else "not a number")
    if col_type == "date":
        value = gra.parse_date(raw)
        return value, (None if value is not None else "not a date")
    raise ValueError(col_type)


# --------------------------------------------------------------------------
# checks: the table's own printed totals against its rows (D7)
# --------------------------------------------------------------------------


def _cell(row, key):
    for i, col in enumerate(row["order"]):
        if col.key == key:
            return row["cells"][i]
    return ""


def _effective(row, col, spec):
    """A row's value in an additive column; a blank cell counts as the
    column named by its `else` rule (A1: EUR rows leave EURO blank)."""
    if col.unless and _cell(row, col.unless):
        return 0
    value, _ = parse("amount", _cell(row, col.key))
    if value is None and col.else_col:
        when_col, when_value = col.else_when
        if _cell(row, when_col) == when_value:
            value, _ = parse("amount", _cell(row, col.else_col))
    return value or 0


def _status(computed, value):
    """PASS when equal; ROUNDING within a few cents of an amount (the source's
    own rounding of converted amounts: stored apart, not a warning), within 0.02
    of a figure up to 100 (a percentage); FAIL otherwise."""
    if computed == value:
        return "PASS"
    few = CENTS if abs(value) > 100 else ROUNDING
    return "ROUNDING" if abs(computed - value) <= few else "FAIL"


ROUNDING = __import__("decimal").Decimal("0.02")
CENTS = __import__("decimal").Decimal("0.10")   # maintainer, 2026-12-31


def checks(result, spec):
    """[(check, printed, computed, status)]: PASS, ROUNDING, FAIL, or
    UNCHECKED for a printed total no rule recomputes (reported, never dropped).
    The table rebuilt from its facts, compared with its printed figures
    (`lib/views`)."""
    from lib import views
    out = views.checks(*views.split(result), spec)
    # A figure the maintainer judged (`known.tsv`) keeps that status, not FAIL.
    return [(name, printed, c, (known_status(result.key, name, printed) or status)
             if status == "FAIL" else status) for name, printed, c, status in out]
