#!/usr/bin/env python3
"""Re-extract every imported year and report the tables that changed (`make regress`).

The baseline of a year is its dump in git (`HEAD:Out/<year>/armtrace-<year>.sql`),
or the one on disk while it is not committed. The new extraction goes to
`Out/.work/regress/<year>/`: nothing under `Out/<year>/` is touched. One process
per year, as many at a time as there are cores. Exit 1 if a table changed or a
year could not be extracted.

    python3 tools/regress.py [year ...]
"""
import os
import sqlite3
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from lib import extract  # noqa: E402

WORK = ROOT / "Out" / ".work" / "regress"


def dump_of(year):
    return f"Out/{year}/armtrace-{year}.sql"


def years():
    return sorted(p.name for p in (ROOT / "Out").glob("[0-9]" * 4) if (ROOT / dump_of(p.name)).exists())


def baseline(year):
    """(dump text, where it is from)."""
    git = subprocess.run(["git", "show", f"HEAD:{dump_of(year)}"], cwd=ROOT,
                         capture_output=True)
    if git.returncode == 0:
        return git.stdout.decode("utf-8"), "git HEAD"
    return (ROOT / dump_of(year)).read_text(encoding="utf-8"), "disk (not in git)"


def rows_by_table(sql):
    """{printed table key, or the SQL table's name for rows of no one table:
    Counter of its rows}."""
    db = sqlite3.connect(":memory:")
    db.executescript(sql)
    keys = {extract.sql_name(k): k for k in extract.specs()}
    out = {}
    for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
        columns = [r[1] for r in db.execute(f'PRAGMA table_info("{name}")')]
        at = columns.index("table_key") if "table_key" in columns else None
        for row in db.execute(f'SELECT * FROM "{name}"'):
            key = keys.get(name) or (row[at] if at is not None else name)
            out.setdefault(key, Counter())[(name, *row)] += 1
    db.close()
    return out


def changed(old, new):
    """[(key, rows gone, rows new)] between two dumps."""
    a, b = rows_by_table(old), rows_by_table(new)
    out = []
    for key in sorted(a.keys() | b.keys()):
        gone = a.get(key, Counter()) - b.get(key, Counter())
        added = b.get(key, Counter()) - a.get(key, Counter())
        if gone or added:
            out.append((key, sum(gone.values()), sum(added.values())))
    return out


def check(year):
    """The report lines of one year, and whether it is as its baseline."""
    old, source = baseline(year)
    folder = WORK / year
    new = folder / f"armtrace-{year}.sql"
    new.unlink(missing_ok=True)
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "extract.log", "w", encoding="utf-8") as log:
        # Exit 1 is also a FAIL check or a refused table: the dump says it ran.
        subprocess.run([sys.executable, "ExtractTables.py", year, "--out", str(folder)],
                       cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
    if not new.exists():
        return [f"{year}: NOT EXTRACTED, see {folder / 'extract.log'}"], False
    found = changed(old, new.read_text(encoding="utf-8"))
    lines = [f"{year} against {source}: " + (f"{len(found)} changed" if found else "no change")]
    lines += [f"  {key:<22} -{gone} +{added} rows" for key, gone, added in found]
    return lines, not found


def main(argv=None):
    wanted = (sys.argv[1:] if argv is None else argv) or years()
    same = True
    with ThreadPoolExecutor(os.cpu_count() or 1) as pool:
        for lines, ok in pool.map(check, wanted):
            print("\n".join(lines), flush=True)
            same = same and ok
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
