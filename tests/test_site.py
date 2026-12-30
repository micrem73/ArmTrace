"""tools/build_site.py on a tiny pipeline output: what the explorer is handed."""
import hashlib
import sqlite3

import pytest

from tools import build_site

URL = "https://documenti.camera.it/x/INTERO_COM.pdf"
FILE = "2025_LXVII_n4_VOLUME_I.pdf"


def make_year(root, year, table_cols="operatore TEXT, euro DECIMAL, euro_raw TEXT",
              listed=("MAE/A1", "MAE/B4")):
    out = root / "Out" / str(year)
    out.mkdir(parents=True)
    with sqlite3.connect(out / f"armtrace-{year}.sqlite") as db:
        db.executescript(f"""
            CREATE TABLE source_file (year INTEGER, file TEXT, sha256 TEXT);
            CREATE TABLE column_def (sql_table TEXT, table_key TEXT, year INTEGER,
                ordinal INTEGER, col TEXT, type TEXT, label_it TEXT);
            CREATE TABLE mae_a1 (year INTEGER, source_file TEXT, pdf_page INTEGER,
                printed_page INTEGER, row_ord INTEGER, {table_cols});
        """)
        db.execute("INSERT INTO source_file VALUES (?, ?, 'abc')", (year, FILE))
        db.execute("INSERT INTO column_def VALUES ('mae_a1', 'MAE/A1', ?, 1,"
                   " 'operatore', 'TEXT', 'Operatore')", (year,))
        # inserted out of printed order: the build must restore it
        name_col = table_cols.split()[0]
        for ord_, name in ((2, "B"), (1, "A")):
            db.execute("INSERT INTO mae_a1 (year, source_file, pdf_page, printed_page,"
                       f" row_ord, {name_col}) VALUES (?, ?, 70, 66, ?, ?)",
                       (year, FILE, ord_, name))
    with sqlite3.connect(out / "tablesindex.sqlite") as db:
        db.execute("CREATE TABLE tables (year TEXT, key TEXT, authority TEXT, article TEXT,"
                   " code TEXT, status TEXT, pages INTEGER, printed TEXT,"
                   " check_verdict TEXT, notes TEXT)")
        for key in listed:
            db.execute("INSERT INTO tables VALUES (?, ?, 'MAE', '', ?, 'ok', 1, '66-66',"
                       " 'PASS', '')", (str(year), key, key.split("/")[-1]))
    manifest = root / "In" / "manifest.tsv"
    manifest.parent.mkdir(exist_ok=True)
    with open(manifest, "a") as f:
        if not manifest.stat().st_size:
            f.write("# year\tleg\tnum\tvol\tfile\tpages\turl\n")
        f.write(f"{year}\t19\t4\tVOLUME I\t{FILE}\t1048\t{URL}\n")


def test_rows_catalogue_and_sources(tmp_path):
    make_year(tmp_path, 2025)
    db_path, years = build_site.build(tmp_path, tmp_path / "site")
    assert years == [2025]
    assert (tmp_path / "site" / "index.html").exists()
    db = sqlite3.connect(db_path)
    assert db.execute("SELECT operatore FROM mae_a1").fetchall() == [("A",), ("B",)]
    assert db.execute("SELECT key, sql_table FROM catalogo ORDER BY key").fetchall() == [
        ("MAE/A1", "mae_a1"), ("MAE/B4", None)]
    assert db.execute("SELECT url FROM fonte").fetchall() == [(URL,)]


def test_charts_are_not_listed(tmp_path):
    """A table the maintainer chose not to import (a chart) would show as a gap."""
    make_year(tmp_path, 2025, listed=("MAE/A1", "MEF/GF"))
    db = sqlite3.connect(build_site.build(tmp_path, tmp_path / "site")[0])
    assert db.execute("SELECT key FROM catalogo").fetchall() == [("MAE/A1",)]


def test_same_input_same_bytes(tmp_path):
    make_year(tmp_path, 2025)
    digests = {hashlib.sha256(build_site.build(tmp_path, tmp_path / out)[0].read_bytes()
                              ).hexdigest() for out in ("a", "b")}
    assert len(digests) == 1


def test_files_addressed_by_content(tmp_path):
    """A browser holding an older database or script must not reuse it."""
    make_year(tmp_path, 2025)
    site = tmp_path / "site"
    build_site.build(tmp_path, site)

    def v(name):
        return hashlib.sha256((site / name).read_bytes()).hexdigest()[:12]

    assert f'fetch("armtrace.sqlite?v={v("armtrace.sqlite")}")' in (site / "app.js").read_text()
    index = (site / "index.html").read_text()
    for name in ("armtrace.sqlite", "style.css", "app.js"):
        assert f'"{name}?v={v(name)}"' in index


def test_years_join_into_one_table(tmp_path):
    make_year(tmp_path, 2024)
    make_year(tmp_path, 2025)
    db = sqlite3.connect(build_site.build(tmp_path, tmp_path / "site")[0])
    assert db.execute("SELECT year, count(*) FROM mae_a1 GROUP BY year").fetchall() == [
        (2024, 2), (2025, 2)]


def test_example_queries_come_from_the_queries_file(tmp_path):
    """queries/<year>.sql (`-- N. Titolo`, its text below, then the query) becomes
    the `esempio` table the SQL view lists; a query that fails is refused."""
    make_year(tmp_path, 2025)
    (tmp_path / "queries").mkdir()
    (tmp_path / "queries" / "2025.sql").write_text(
        "-- header, not an example\n\n"
        "-- 1. Gli operatori\n--    Uno per riga,\n--    in ordine.\n"
        "SELECT operatore FROM mae_a1;\n\n"
        "-- 2. Quante righe\nSELECT count(*) AS n FROM mae_a1;\n", encoding="utf-8")
    db = sqlite3.connect(build_site.build(tmp_path, tmp_path / "site")[0])
    assert db.execute("SELECT year, n, titolo, testo, sql FROM esempio ORDER BY n").fetchall() == [
        (2025, 1, "Gli operatori", "Uno per riga, in ordine.", "SELECT operatore FROM mae_a1"),
        (2025, 2, "Quante righe", "", "SELECT count(*) AS n FROM mae_a1")]
    (tmp_path / "queries" / "2025.sql").write_text(
        "-- 1. Rotta\nSELECT nothing FROM nowhere;\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="Rotta"):
        build_site.build(tmp_path, tmp_path / "site")


def test_renamed_column_is_refused_not_guessed(tmp_path):
    """A column renamed in another year needs a migration in the extractor."""
    make_year(tmp_path, 2024, table_cols="ditta TEXT, euro DECIMAL, euro_raw TEXT")
    make_year(tmp_path, 2025)
    with pytest.raises(SystemExit, match="mae_a1"):
        build_site.build(tmp_path, tmp_path / "site")


def test_extracted_table_missing_from_list_is_refused(tmp_path):
    make_year(tmp_path, 2025, listed=("MAE/B4",))
    with pytest.raises(SystemExit, match="MAE/A1"):
        build_site.build(tmp_path, tmp_path / "site")

