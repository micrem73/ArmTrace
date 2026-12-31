"""`make regress` names the tables whose rows changed (tools/regress.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools import regress  # noqa: E402

DUMP = """
CREATE TABLE mae_a1 (year INTEGER, euro REAL);
CREATE TABLE check_result (year INTEGER, table_key TEXT, status TEXT);
CREATE TABLE company (id INTEGER, name TEXT);
INSERT INTO mae_a1 VALUES (2025, 1.0);
INSERT INTO check_result VALUES (2025, 'MEF/UE', 'PASS');
INSERT INTO company VALUES (1, 'ALFA');
"""


def test_equal_dumps_have_no_change():
    assert regress.changed(DUMP, DUMP) == []


def test_changes_are_named_by_printed_table():
    new = DUMP.replace("1.0)", "2.0)").replace("'PASS'", "'FAIL'") \
        + "INSERT INTO company VALUES (2, 'BETA');"
    assert regress.changed(DUMP, new) == [
        ("MAE/A1", 1, 1), ("MEF/UE", 1, 1), ("company", 0, 1)]
