#!/usr/bin/env python3
"""ExtractTables -- the tables of one year, read in the source volumes, into SQL.

    python3 ExtractTables.py 2025                  every table with agreed columns
    python3 ExtractTables.py 2025 --only MEF/EE    one table (repeatable)
    python3 ExtractTables.py 2025 --only MEF/EE --out DIR
                                                   that table alone, in DIR
    python3 ExtractTables.py 2025 --merge DIR...   Out/<year>/ from those DIRs

        ->  Out/<year>/armtrace-<year>.sqlite
            Out/<year>/armtrace-<year>.sql        the deliverable: a plain dump

One SQL table per printed table, holding its facts (DECISIONS.md 2026-10-20):
the data rows only, in the columns agreed in `lib/data/columns.tsv`, each value
beside its printed text (`<col>_raw`), and on every row its year, source file,
PDF and printed page and printed order (`row_ord`). A group printed once (MAE
A1's operator heading, MEF II's `Ditta` on a company's first line) is a column
on every row. Headings, subtotals and totals are layout: the figures a table
prints are in `printed_figure`, and `view_def` says how to rebuild the printed
table from the facts (`lib/views.py` does: `views.from_db`, `views.render`).
So any column adds up as it is: no subtotal or total row to filter out. A table
that prints a year window (T2) has one row per printed row and year.

Shared tables:
    source_file    each source volume and its SHA-256
    column_def     each printed column (`ordinal`, header order), its SQL column
                   and type, the label printed in that year, and `sum_sql`: how a
                   row adds to the table's printed totals. Sum with it, not the
                   bare column: MAE A1's `euro` is blank on EUR lines and excludes
                   customs-value lines (`SELECT total(<sum_sql>) FROM mae_a1`)
    printed_figure every figure the table prints that is not a fact: its subtotal
                   and total rows, one line per printed cell (`ordinal`), at the
                   place printed (`row_ord`), with the group closed (`grp`); and
                   its summary lines (`kind` summary, MAE A1's last page: `label`)
    view_def       per table and year, how the printed table is laid out (JSON):
                   the group column and how it prints (a heading, or on its first
                   row only), the summed columns with their `sum_sql`, the year
                   window; and its `caption`, the lines printed above its header
                   (and on its cover page), as printed, one per line
    table_note     notes printed under a table
    company        ArmTrace's id and name of each company a table of the year names
                   (its `id_ditta`: `lib/companies.py`)
    company_name   every printed spelling of each; in the year's database only
    country        ArmTrace's id and name of each nation a table of the year names
                   (its `id_nazione`, `id_nazioni`: `lib/countries.py`), and in
    country_name   every printed spelling of each; only where a nation is named
    bank           the same for each bank a MEF table names (`id_banca`: `lib/banks.py`)
    extract_issue  what could not be read with confidence, with its reason
    check_result   every printed figure against the facts (D7): the table
                   rebuilt, compared with what it prints

Amounts are parsed exactly (Decimal) and written to the dump as exact decimal
literals; SQLite stores them as REAL, so a SUM inside SQLite is a float sum.
The printed text is always in `<col>_raw`. Exit status 1 when a table is
refused, or a check FAILs: the run says so, it does not hide it.
"""
import argparse
import hashlib
import json
from decimal import Decimal
import shutil
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib import banks, companies, countries, extract, layout, source, views  # noqa: E402

SQL_TYPE = {"text": "TEXT", "code": "TEXT", "group": "TEXT", "carry": "TEXT", "date": "TEXT",
            "amount": "DECIMAL", "number": "DECIMAL"}
META = ["year INTEGER", "source_file TEXT", "pdf_page INTEGER", "printed_page INTEGER",
        "row_ord INTEGER"]

SHARED = """
CREATE TABLE source_file (year INTEGER, file TEXT, sha256 TEXT, PRIMARY KEY (year, file));
CREATE TABLE column_def (sql_table TEXT, table_key TEXT, year INTEGER, ordinal INTEGER,
    col TEXT, type TEXT, label_it TEXT, sum_sql TEXT, PRIMARY KEY (sql_table, year, ordinal));
CREATE TABLE printed_figure (year INTEGER, table_key TEXT, kind TEXT, row_ord INTEGER,
    pdf_page INTEGER, printed_page INTEGER, grp TEXT, ordinal INTEGER, label TEXT,
    value DECIMAL, value_raw TEXT);
CREATE TABLE view_def (year INTEGER, table_key TEXT, sql_table TEXT, definition TEXT,
    caption TEXT, PRIMARY KEY (year, table_key));
CREATE TABLE table_note (year INTEGER, table_key TEXT, pdf_page INTEGER,
    printed_page INTEGER, text TEXT);
CREATE TABLE extract_issue (year INTEGER, table_key TEXT, pdf_page INTEGER,
    kind TEXT, detail TEXT);
CREATE TABLE check_result (year INTEGER, table_key TEXT, check_name TEXT,
    printed TEXT, computed DECIMAL, status TEXT);
CREATE TABLE company (id INTEGER PRIMARY KEY, name TEXT);
CREATE TABLE bank (id INTEGER PRIMARY KEY, name TEXT);
"""
SHARED_TABLES = {"source_file", "column_def", "printed_figure", "view_def", "table_note",
                 "extract_issue", "check_result", "company", "company_name", "bank", "country",
                 "country_name"}
# not per table: `finish` writes them
YEAR_WIDE = {"source_file", "company", "company_name", "bank", "country", "country_name"}


def columns_of(spec):
    """[(sql column, type)] of one table, in printed order."""
    out = [(spec.group.key, "group")] if spec.group else []
    # A column read from the cells' fill (T15's `scadute`) follows the printed ones of
    # its kind: a whole number, nothing printed (`_raw` none).
    for col in spec.printed + spec.colours:
        if col.colour:
            out.append((col.key, "number"))
            continue
        if col.type in ("rowsum", "group"):
            continue                # a figure (`printed_figure`), or the group, above
        if col.type == "years":
            # One row per printed row and year: `anno`, then each measure (T10:
            # `N.`, `Valore in €`, `%` under every `Anno <year>`).
            years = [("anno_da", "year"), ("anno_a", "year_end")] if col.span is not None \
                else [("anno", "year")]                 # periods (T3): first and last year
            out += [y for y in years if y not in out] + [
                (col.key, "text" if col.prints_text else "amount")]
        elif col.type == "anno":
            out.append((col.key, "year"))       # a transposed table's year (T9)
        else:
            out.append((col.key, col.type))
    if spec.link:
        out.append((spec.link.key, "link"))
    out += [(c.key, "link") for c in spec.units]
    out += [(c.key, "link" if c.type == "bank" else "code")
            for c in spec.columns if c.type in ("bank", "cab")]
    if spec.company:
        out.append((spec.company.key, "link"))
    out += [(c.key, "companies") for c in spec.company_lists]
    if spec.country:
        out.append((spec.country.key, "link"))
    out += [(c.key, "countries") for c in spec.country_lists]
    return out


def create(db, name, spec):
    cols = list(META)
    for col, kind in columns_of(spec):
        if kind in ("year", "year_end", "link"):
            cols.append(f"{col} INTEGER")
        elif kind in ("amount", "number"):
            cols += [f"{col} DECIMAL", f"{col}_raw TEXT"]
        elif kind == "date":
            cols += [f"{col} TEXT", f"{col}_raw TEXT"]
        else:
            cols.append(f"{col} TEXT")
    cols.append("flags TEXT")
    db.execute(f"CREATE TABLE {name} ({', '.join(cols)})")


def records(year, result, spec):
    """The facts of one table as SQL rows, and the issues their values raise."""
    rows, issues = [], []
    ids, unknown = companies.load()[1], set()
    bank_ids = banks.load()[1]
    nations, nameless, nation_of = countries.load()[1], set(), {}      # row_ord -> id

    def nation(name, col, page):
        """The ids `country-names.tsv` gives a printed name (none for id 0)."""
        if name not in nations:
            if name not in nameless:
                nameless.add(name)
                issues.append((page, "country", f"{col} {name!r}: no id in "
                               "lib/data/country-names.tsv"))
            return [None]
        ids_ = nations[name]
        return list(ids_) if isinstance(ids_, tuple) else [ids_] if ids_ else []

    corrected = {(r["col"], r["printed"]): r["corrected"] for r in extract._rows("corrections.tsv")
                 if r["table"] == spec.table}
    by_key = {c.key: c for c in spec.columns}
    for r in result.rows:
        if r["kind"] != "data":
            continue
        meta = [int(year), r["source_file"], r["pdf_page"], r["printed_page"], r["row_ord"]]
        values, flags = {}, []
        if spec.group:
            values[spec.group.key] = r["group"]
        if spec.link:
            values[spec.link.key] = r.get("link")
        for c in spec.units:
            values[c.key] = r.get("units", {}).get(c.key, r.get("unit"))
        flags += r.get("notes", [])
        years = {}
        for i, col in enumerate(r["order"]):
            raw = r["cells"][i]
            if col.type == "years":
                years.setdefault(r["year_of"][i], {})[col.key] = raw
                continue
            if col.type == "gap":
                if raw:
                    issues.append((r["pdf_page"], "gap", f"{raw!r} between two year blocks"))
                continue
            if col.type in ("rowsum", "group"):
                continue            # a figure; the group's heading, set above
            if col.type == "anno":
                values[col.key] = int(raw)
                continue
            fixed = corrected.get((col.key, raw))
            if fixed is not None:       # the maintainer's correction (corrections.tsv)
                flags.append(f"{col.key}: corrected, printed {raw!r}")
            value, problem = extract.parse(col.type, fixed if fixed is not None else raw)
            if problem:
                flags.append(f"{col.key}: {problem}")
                issues.append((r["pdf_page"], problem, f"{col.key} {raw!r}"))
            if value is None and col.key in r.get("implied", {}):
                value = r["implied"][col.key]
            if col.type in ("amount", "number", "date"):
                values[col.key] = str(value) if value is not None else None
                values[f"{col.key}_raw"] = raw or None
            else:
                values[col.key] = value
        if spec.company:
            name = values.get(spec.company.of)
            values[spec.company.key] = ids.get(name) or None
            if name and name not in ids and name not in unknown:
                unknown.add(name)
                issues.append((r["pdf_page"], "company", f"{spec.company.of} {name!r}: no id "
                               "in lib/data/company-names.tsv"))
        for col in spec.columns:
            # A bank's id by its name, the CAB its branch (lib/banks.py).
            if col.type == "cab":
                values[col.key] = banks.cab(values.get(col.of))
            elif col.type == "bank" and values.get(col.of):
                values[col.key] = banks.id_of(values[col.of], bank_ids)
                if values[col.key] is None and values[col.of] not in unknown:
                    unknown.add(values[col.of])
                    issues.append((r["pdf_page"], "bank", f"{col.of} {values[col.of]!r}: no id "
                                   "in lib/data/bank-names.tsv"))
        if spec.country:
            col = spec.country
            name = values.get(col.of)
            found = nation(name, col.of, r["pdf_page"]) if name else []
            values[col.key] = found[0] if found else None
            if not name and col.from_unit:      # the nation of the row opening its unit
                opener = r.get("units", {}).get(col.from_unit, r.get("unit"))
                values[col.key] = nation_of.get(opener)
            nation_of[r["row_ord"]] = values[col.key]
        for col in spec.country_lists:
            found = [i for n in countries.split_list(values.get(col.of))
                     for i in nation(n, col.of, r["pdf_page"])]
            values[col.key] = json.dumps(found) if found else None
        for col in spec.company_lists:
            # The companies a cell lists (Difesa 4): their ids, in printed order,
            # null where a name has none yet (`lib/companies.split_list`).
            names = companies.split_list(values.get(col.of))
            # A word that names no company (id 0) is left out of the list.
            names = [n for n in names if ids.get(n) != 0]
            listed = [i for n in names for i in (ids[n] if isinstance(ids.get(n), tuple)
                                                 else [ids.get(n)])]
            values[col.key] = json.dumps(listed) if names else None
            for name in names:
                if name not in ids and name not in unknown:
                    unknown.add(name)
                    issues.append((r["pdf_page"], "company", f"{col.of} {name!r}: no id "
                                   "in lib/data/company-names.tsv"))
        flag = "; ".join(flags) or None
        # A year where the row prints nothing is no row (T10's TURCHIA: 2023 only);
        # the edition's year is, when a `once` value goes there (3B's Importo).
        once = [c.key for c in spec.printed if c.once]
        printed = {a: m for a, m in years.items()
                   if any(m.values()) or (once and a == int(year))} or years
        for anno, measured in (sorted(printed.items()) or [(None, {})]):
            here = dict(values)
            if years and anno != int(year):
                for key in once:        # printed once: on the edition year's row
                    here[key] = here[f"{key}_raw"] = None
            for key, raw in measured.items():
                col = by_key[key]
                if col.scales:          # a unit (T6 `Mrd`): its multiplier, the value scaled
                    continue
                if col.colour:          # read from the fill: a number, nothing printed
                    here[key], here[f"{key}_raw"] = (raw or None), None
                    continue
                if col.prints_text:     # a year's own text (T14.1's operator)
                    here[key] = raw or None
                    continue
                if col.rank:            # a position, `(76)`
                    m = extract.RANK.fullmatch(raw or "")
                    here[key], here[f"{key}_raw"] = (m.group(1) if m else None), raw or None
                    if raw and not m:
                        issues.append((r["pdf_page"], "not a rank", f"{key} {anno} {raw!r}"))
                    continue
                value, problem = extract.parse("years", raw)
                if problem:
                    issues.append((r["pdf_page"], problem, f"{key} {anno} {raw!r}"))
                here[key] = str(value) if value is not None else None
                here[f"{key}_raw"] = raw or None
            for col in (c for c in spec.printed if c.scales):
                raw = measured.get(col.key)
                factor = extract.SCALES.get(raw or "")
                here[col.key], here[f"{col.key}_raw"] = factor, raw or None
                if raw and factor is None:
                    issues.append((r["pdf_page"], "not a unit", f"{col.key} {anno} {raw!r}"))
                if factor is not None and here.get(col.scales) is not None:
                    scaled = Decimal(here[col.scales]) * factor
                    here[col.scales] = str(scaled.normalize().quantize(1)
                                           if scaled == scaled.to_integral() else scaled)
            if spec.company and by_key[spec.company.of].type == "years":
                # Each year names its own company (T14.1's operator).
                name = here.get(spec.company.of)
                here[spec.company.key] = ids.get(name) or None
                if name and name not in ids and name not in unknown:
                    unknown.add(name)
                    issues.append((r["pdf_page"], "company", f"{spec.company.of} {name!r}: no id "
                                   "in lib/data/company-names.tsv"))
            out = list(meta)
            for col, kind in columns_of(spec):
                if kind == "year_end":
                    span = next(c.span for c in spec.printed if c.span is not None)
                    out.append(anno + span if anno is not None else None)
                    continue
                out.append(anno if kind == "year" and anno is not None else here.get(col))
                if kind in ("amount", "number", "date"):
                    out.append(here.get(f"{col}_raw"))
            rows.append(out + [flag])
    return rows, issues


def figures(year, key, result):
    """`printed_figure` rows: each printed cell of a subtotal or total row, and
    each summary line, with the issues a figure's value raises."""
    rows, issues = [], []
    for r in result.rows:
        if r["kind"] == "data":
            # A row's own printed total (3B's `Nel quadriennio`) is a figure.
            for i, (col, raw) in enumerate(zip(r["order"], r["cells"])):
                if col.type == "rowsum" and raw:
                    value, problem = extract.parse("amount", raw)
                    if problem:
                        issues.append((r["pdf_page"], problem, f"{col.key} {raw!r}"))
                    rows.append((int(year), key, "rowsum", r["row_ord"], r["pdf_page"],
                                 r["printed_page"], None, i, None,
                                 str(value) if value is not None else None, raw))
            continue
        if r["kind"] not in views.FIGURE_KINDS:
            continue
        for i, (col, raw) in enumerate(zip(r["order"], r["cells"])):
            if not raw:
                continue
            # A value may carry a comment, `265.139.737,31 (pari a 3,43 %)`; a
            # cell may be that comment alone (G1, I): the text is kept as printed.
            value, problem = extract.parse("amount", raw.split(" (")[0].strip())
            if raw.startswith("(pari a"):
                value, problem = None, None
            # A summary line's label printed in a value column (`di cui:` under N2's
            # total) is the label, not a misread figure.
            label = any(rx.search(raw) for rx, _ in extract.specs(year)[key].totals) \
                if r["kind"] == "line" else False
            if problem and col.sum and not extract.TOTAL_LEAD.match(raw) \
                    and not extract.SUBTOTAL_TAIL.match(raw) and not label:
                issues.append((r["pdf_page"], problem, f"{r['kind']} {col.key} {raw!r}"))
            rows.append((int(year), key, r["kind"], r["row_ord"], r["pdf_page"],
                         r["printed_page"], r["group"], i, None,
                         str(value) if value is not None else None, raw))
    for pdf_page, printed_page, label, raw in result.totals:
        value = extract.parse("amount", raw)[0]
        rows.append((int(year), key, "summary", None, pdf_page, printed_page, None, None,
                     label, str(value) if value is not None else None, raw))
    return rows, issues


def column_labels(spec, result, year):
    """[(printed label, spec column)] for `column_def`: the header as read, one
    line per printed column. A layout the rebuild does not draw (`printed_view`)
    gets one line per SQL column, its agreed label with the years named: its
    header is not one label per column (T9 prints its years as columns)."""
    if spec.printed_view:
        return list(zip(result.labels, result.columns))
    seen, out = set(), []
    for col in spec.printed:
        if col.key not in seen:
            seen.add(col.key)
            out.append(("|".join(extract.year_label(x, year) for x in col.labels), col))
    return out


def view_def(spec, result):
    """How the printed table is laid out, for rebuilding it (`lib/views`)."""
    carry = next((c for c in spec.printed if c.type == "carry"), None)
    group = spec.group or carry
    # Only where false: the table has no as-printed view, its rows only (multi-year layouts).
    hidden = {} if spec.printed_view else {"printed_view": False}
    # Carried values printed again on every row (2024 MEF/UE), none taken from
    # the row above: the rebuild blanks no repeat.
    data = [r for r in result.rows if r["kind"] == "data"]
    at = [i for i, c in enumerate(data[0]["order"]) if c.type == "carry"] if data else []
    # A page's first row may be marked carried though printed: not counted.
    within = [b for a, b in zip(data, data[1:]) if a["pdf_page"] == b["pdf_page"]]
    if (at and not any(set(at) & set(r.get("carried", ())) for r in within)
            and sum(all(a["cells"][i] and a["cells"][i] == b["cells"][i] for i in at)
                    for a, b in zip(data, data[1:])) > len(data) / 4):
        hidden["repeats"] = True
    # Numbers that open a unit: the rebuild prints what follows them again.
    openers = [c.key for c in spec.printed if c.type == "code"
               and c.key in {u.of for u in spec.units}]
    if openers:
        hidden["openers"] = openers
    return json.dumps({
        **hidden,
        "group": group.key if group else None,
        "group_prints": ("heading" if spec.group else "first_row") if group else None,
        "summed": {c.key: c.sum_sql() for c in spec.printed if c.sum},
        "years": ({"year_col": "anno_da" if any(c.span is not None for c in spec.printed)
                   else "anno", "value_cols": [c.key for c in spec.printed
                                                      if c.type == "years"]}
                  if spec.years else None),
        "subtotals": any(r["kind"] == "subtotal" for r in result.rows),
        "total": any(r["kind"] == "total" for r in result.rows),
        "summary": bool(result.totals),
        # Each item's amount: JOIN ON amount.row_ord = item.<col> (same year);
        # each row's unit (A1 authorisation): its opener row's row_ord in <unit_col>.
        "link": ({"col": spec.link.key, "amount": spec.link.link[0], "item": spec.link.link[1],
                  "unit": spec.link.link[2], "unit_col": spec.unit.key if spec.unit else None}
                 if spec.link else None),
    }, sort_keys=True)


def extract_one(db, year, key, spec):
    """Read one table into `db`. Returns (fails, refusal or None)."""
    name = extract.sql_name(key)
    try:
        result = extract.read_table(year, key, spec)
    except extract.Refused as exc:
        db.execute("INSERT INTO extract_issue VALUES (?,?,?,?,?)",
                   (int(year), key, None, "refused", str(exc)))
        print(f"  {key:<14} REFUSED {exc}")
        return 0, str(exc)
    create(db, name, spec)
    rows, issues = records(year, result, spec)
    if rows:
        db.executemany(f"INSERT INTO {name} VALUES ({','.join('?' * len(rows[0]))})", rows)
    else:
        issues.append((None, "empty", "no row read: no header matched, or nothing under it"))
    for i, (label, col) in enumerate(column_labels(spec, result, year)):
        db.execute("INSERT OR IGNORE INTO column_def VALUES (?,?,?,?,?,?,?,?)",
                   (name, key, int(year), i, col.key, col.type, label, col.sum_sql()))
    shown, problems = figures(year, key, result)
    issues += problems
    db.executemany("INSERT INTO printed_figure VALUES (?,?,?,?,?,?,?,?,?,?,?)", shown)
    db.execute("INSERT INTO view_def VALUES (?,?,?,?,?)",
               (int(year), key, name, view_def(spec, result), "\n".join(result.caption) or None))
    db.executemany("INSERT INTO table_note VALUES (?,?,?,?,?)",
                   [(int(year), key, p, pp, text) for p, pp, text in result.notes])
    db.executemany("INSERT INTO extract_issue VALUES (?,?,?,?,?)",
                   [(int(year), key, p, kind, detail)
                    for p, kind, detail in result.issues + issues])
    results = extract.checks(result, spec)
    db.executemany("INSERT INTO check_result VALUES (?,?,?,?,?,?)",
                   [(int(year), key, name_, printed,
                     str(c) if c is not None else None, status)
                    for name_, printed, c, status in results])
    tally = {s: sum(1 for x in results if x[3] == s)
             for s in ("PASS", "ROUNDING", "PRINT", "FAIL", "UNCHECKED")}
    print(f"  {key:<14} {len(rows):>6} rows  pages {result.pages}  "
          f"issues {len(result.issues) + len(issues)}  checks "
          + " ".join(f"{s} {n}" for s, n in tally.items() if n))
    return tally["FAIL"], None


def merge(db, year, part):
    """Copy every table of one per-table database (`--out`) into `db`."""
    db.execute("ATTACH DATABASE ? AS part", (str(part),))
    for name, sql in db.execute("SELECT name, sql FROM part.sqlite_master "
                                "WHERE type='table'").fetchall():
        if name in SHARED_TABLES:
            if name not in YEAR_WIDE:
                db.execute(f"INSERT INTO {name} SELECT * FROM part.{name}")
            continue
        # `main.`: unqualified, SQLite would find and drop the part's own table.
        db.execute(f"DROP TABLE IF EXISTS main.{name}")
        db.execute(sql)
        db.execute(f"INSERT INTO {name} SELECT * FROM part.{name}")
    db.commit()
    db.execute("DETACH DATABASE part")


def add_countries(db):
    """`country` and `country_name`: the nations the year's tables name, each with
    every spelling known for it (lib/countries.py). No nation, no tables: the dump
    of a table naming none, which its verdict is tied to, is as without them."""
    used = set()
    for key, spec in extract.specs().items():
        name = extract.sql_name(key)
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone():
            continue
        if spec.country:
            used |= {i for (i,) in db.execute(
                f"SELECT DISTINCT {spec.country.key} FROM {name}") if i}
        for col in spec.country_lists:
            for (ids,) in db.execute(f"SELECT {col.key} FROM {name} WHERE {col.key} IS NOT NULL"):
                used |= {i for i in json.loads(ids) if i}
    db.execute("DROP TABLE IF EXISTS country")
    db.execute("DROP TABLE IF EXISTS country_name")
    if not used:
        return
    named, spellings = countries.load()
    db.execute("CREATE TABLE country (id INTEGER PRIMARY KEY, name TEXT)")
    db.execute("CREATE TABLE country_name (name TEXT, id INTEGER, PRIMARY KEY (name, id))")
    db.executemany("INSERT INTO country VALUES (?,?)", [(i, named[i]) for i in sorted(used)])
    db.executemany("INSERT INTO country_name VALUES (?,?)", sorted(
        (s, i) for s, i in spellings.items() if isinstance(i, int) and i in used))


def add_company_names(db, used):
    """`company_name`: every spelling known for each company the year names
    (lib/data/company-names.tsv). Not in one table's own database (`--only KEY --out`): its verdict is
    tied to its dump, which another year's spelling must not change."""
    db.execute("CREATE TABLE company_name (name TEXT, id INTEGER, PRIMARY KEY (name, id))")
    db.executemany("INSERT INTO company_name VALUES (?,?)", sorted(
        (s, i) for s, i in companies.load()[1].items() if isinstance(i, int) and i in used))


def finish(db, year, out_dir, whole):
    """Record the source files of every table in `db`, write the dump."""
    files = {}
    keys = {k for (k,) in db.execute("SELECT DISTINCT table_key FROM column_def")}
    keys |= {k for (k,) in db.execute("SELECT DISTINCT table_key FROM extract_issue")}
    for key in sorted(keys):
        for seg in source.segments(year, key):
            files[seg["source_file"]] = seg["sha256"]
    db.execute("DELETE FROM source_file")
    for name, sha in sorted(files.items()):
        db.execute("INSERT INTO source_file VALUES (?,?,?)", (int(year), name, sha))
    named, used = companies.load()[0], set()
    for key, spec in extract.specs().items():
        name = extract.sql_name(key)
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone():
            continue
        if spec.company:
            used |= {i for (i,) in db.execute(f"SELECT DISTINCT {spec.company.key} "
                                              f"FROM {name}") if i}
        for col in spec.company_lists:
            for (ids,) in db.execute(f"SELECT {col.key} FROM {name} WHERE {col.key} IS NOT NULL"):
                used |= {i for i in json.loads(ids) if i}
    add_countries(db)
    views.add_register(db)
    db.execute("DELETE FROM company")
    db.executemany("INSERT INTO company VALUES (?,?)", [(i, named[i]) for i in sorted(used)])
    db.execute("DROP TABLE IF EXISTS company_name")
    if whole:
        add_company_names(db, used)
    # The banks the year's MEF tables name (lib/banks.py).
    bank_names, banked = banks.load()[0], set()
    for key, spec in extract.specs().items():
        name = extract.sql_name(key)
        cols = [c.key for c in spec.columns if c.type == "bank"]
        if cols and db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone():
            banked |= {i for (i,) in db.execute(f"SELECT DISTINCT {cols[0]} FROM {name}") if i}
    db.execute("DELETE FROM bank")
    db.executemany("INSERT INTO bank VALUES (?,?)", [(i, bank_names[i]) for i in sorted(banked)])
    db.commit()
    dump = out_dir / f"armtrace-{year}.sql"
    with open(dump, "w", encoding="utf-8", newline="\n") as fh:
        for line in db.iterdump():
            fh.write(line + "\n")
    return hashlib.sha256(dump.read_bytes()).hexdigest()[:12]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    parser.add_argument("year")
    parser.add_argument("--only", action="append", default=None)
    parser.add_argument("--out", type=Path, help="write to this folder instead of "
                        "Out/<year>/, from scratch: one table's own database (import-year)")
    parser.add_argument("--merge", type=Path, nargs="+", metavar="DIR",
                        help="assemble Out/<year>/ from the `--out` folders given, "
                        "in table index order (the dump is the one a full run writes)")
    args = parser.parse_args(argv)
    year = args.year
    specs = extract.specs(year)
    order = source.table_keys(year)
    out_dir = args.out or layout.year_dir(year)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"armtrace-{year}.sqlite"
    tmp = path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    db = sqlite3.connect(tmp)
    failed, refused = 0, []
    if args.merge:
        db.executescript(SHARED)
        parts = {}
        for folder in args.merge:
            part = folder / f"armtrace-{year}.sqlite"
            if not part.exists():           # a table with no agreed columns yet
                continue
            with sqlite3.connect(part) as pdb:
                for (key,) in pdb.execute("SELECT DISTINCT table_key FROM column_def "
                                          "UNION SELECT table_key FROM extract_issue"):
                    parts[key] = part
                failed += pdb.execute("SELECT count(*) FROM check_result "
                                      "WHERE status='FAIL'").fetchone()[0]
                refused += [k for (k,) in pdb.execute(
                    "SELECT table_key FROM extract_issue WHERE kind='refused'")]
        for key in sorted(parts, key=order.index):
            merge(db, year, parts[key])
            print(f"  {key:<14} merged from {parts[key].parent}")
    else:
        keys = args.only or [k for k in order if k in specs]
        if args.only and path.exists() and not args.out:
            # `--only` replaces those tables and keeps the rest, as in step 1.
            db.close()
            shutil.copyfile(path, tmp)
            db = sqlite3.connect(tmp)
            for key in keys:
                db.execute(f"DROP TABLE IF EXISTS {extract.sql_name(key)}")
                for table in SHARED_TABLES - YEAR_WIDE:
                    db.execute(f"DELETE FROM {table} WHERE table_key=?", (key,))
        else:
            db.executescript(SHARED)
        for key in keys:
            fails, refusal = extract_one(db, year, key, specs[key])
            failed += fails
            if refusal:
                refused.append(key)
    if args.merge or not args.only:
        # A summary against the table it summarises (`lib/data/views.tsv`): only
        # the assembled year holds both.
        cross = views.cross_checks(db, year)
        db.executemany("INSERT INTO check_result VALUES (?,?,?,?,?,?)", cross)
        failed += sum(1 for c in cross if c[5] == "FAIL")
        print("  cross-table checks: " + ", ".join(
            f"{s} {sum(1 for c in cross if c[5] == s)}" for s in ("PASS", "ROUNDING", "FAIL")
            if any(c[5] == s for c in cross)))
    digest = finish(db, year, out_dir, whole=not (args.out and len(args.only or []) == 1))
    db.close()
    tmp.replace(path)
    print(f"  wrote {path}\n  wrote {out_dir / f'armtrace-{year}.sql'} (sha256 {digest})")
    return 1 if failed or refused else 0


if __name__ == "__main__":
    sys.exit(main())
