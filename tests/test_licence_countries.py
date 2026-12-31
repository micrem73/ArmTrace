"""tools/licence_countries.py: which country each licence of MAE A1 went to, with a degree.

The countries are deduced, never printed beside the licence: a test here fails when the
tool says more than the tables show.
"""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import licence_countries as lc  # noqa: E402

DB = ROOT / "site" / "armtrace.sqlite"


def licence(ident, euro, cats=("001",), firm=1, date="2025-06-01"):
    return {"id": ident, "firm": firm, "date": date, "value": euro * 100, "items": frozenset(cats)}


def country(n, euro, cats=("001",)):
    return {"n": n, "value": euro * 100, "items": frozenset(cats)}


def test_two_groups_that_make_the_total_decide_nothing():
    cands = [licence(i, euro) for i, euro in enumerate((10, 20, 30))]
    cands.append(licence(3, 0))
    assert len(lc.Subsets(cands).find(3000, 2)) == 2  # 30 alone, 10 + 20
    found, _ = lc.solve({"X": country(2, 30)}, cands, {})
    assert found == {}


def test_one_group_is_taken_and_its_chance_of_being_a_coincidence_told():
    cands = [licence(1, 1234), licence(2, 5678), licence(3, 99999)]
    found, _ = lc.solve({"X": country(2, 6912)}, cands, {})
    assert {k: v["country"] for k, v in found.items()} == {1: "X", 2: "X"}
    assert all(v["grade"] == "forte" for v in found.values())


def test_a_payment_whose_country_lacks_the_category_is_refused():
    cands = [licence(1, 1000, ("003",))]
    payments = [{"firm": 1, "number": 100100, "country": "X", "paid": 100000}]
    links, refused = lc.payment_links(payments, cands, {"X": [country(1, 5, ("010",))]}, 99000)
    assert links == {} and len(refused) == 1
    links, refused = lc.payment_links(payments, cands, {"X": [country(1, 5, ("003",))]}, 99000)
    assert links[1][0]["grade"] == "forte" and refused == []


def test_an_old_number_and_a_part_payment_are_weaker():
    cands = [licence(1, 1000), licence(2, 7000, ("018",), firm=2)]
    countries = {"X": [country(1, 1000)], "Y": [country(1, 7000, ("018",))]}
    payments = [{"firm": 1, "number": 90000, "country": "X", "paid": 100000},
                {"firm": 2, "number": 100200, "country": "Y", "paid": 350000}]
    links, _ = lc.payment_links(payments, cands, countries, 99000)
    assert links[1][0]["grade"] == "probabile" and links[2][0]["grade"] == "debole"


@pytest.fixture(scope="module")
def rows():
    if not DB.exists():
        pytest.skip("site/armtrace.sqlite missing: python3 tools/build_site.py")
    return lc.build(DB, 2025)


def test_every_licence_is_there_once_and_the_totals_agree(rows):
    assert len(rows) == 2576
    assert sum(not r["programma"] for r in rows) == 2292


def test_countries_the_totals_alone_fix(rows):
    at = {}
    for r in rows:
        at.setdefault(r["paese"], []).append((r["operatore"], r["data"], r["euro"]))
    assert ("BENELLI ARMI S.p.A.", "2025-10-30", "4975.00") in at["BRUNEI"]
    assert {("FIOCCHI MUNIZIONI S.p.A.", "2025-02-19", "170000.00"),
            ("ITALWATT S.r.l.", "2025-02-26", "9992.00")} <= set(at["CIPRO"])


def test_no_country_without_a_degree_and_a_reason(rows):
    for r in rows:
        assert r["grado"] in lc.GRADES, r
        assert bool(r["paese"]) == (r["grado"] != lc.UNKNOWN), r
        assert not (r["paese"] and r["paesi_possibili"]), r
        assert not r["paese"] or r["prova"], r
        assert "#page=" in r["url_a1"]


def test_two_runs_give_the_same_rows(rows):
    assert lc.build(DB, 2025) == rows


def test_no_country_receives_more_than_it_prints(rows):
    db = lc.sqlite3.connect(f"{DB.as_uri()}?mode=ro", uri=True)
    db.row_factory = lc.sqlite3.Row
    for table, countries in zip((False, True), lc.totals(db, 2025)):
        pool = [dict(r, cents=round(100 * float(r["euro"]))) for r in rows if bool(r["programma"]) == table]
        assert lc.over(pool, countries) == []
    db.close()


def test_licences_are_chosen_by_country_number_material_and_company(rows):
    cyprus = lc.select(rows, paese="cipro")
    assert cyprus and all(r["paese"] == "CIPRO" or "CIPRO" in r["paesi_possibili"] for r in cyprus)
    assert [r["operatore"] for r in lc.select(rows, numero=99892)] == ["FIOCCHI MUNIZIONI S.p.A."]
    assert all("MISCELATORE" in r["materiali"] for r in lc.select(rows, materiale="miscelatore"))
    both = lc.select(rows, azienda="pravisani", materiale="miscelatore")
    assert both and all("PRAVISANI" in r["operatore"] for r in both)
    assert lc.select(rows, paese="atlantide") == []
    # "niger" must not take Nigeria's licences
    assert all(r["paese"] != "NIGERIA" for r in lc.select(rows, paese="niger"))


def test_exports_count_every_row_that_is_surely_or_probably_the_licence(rows):
    # Customs cuts two of this licence's five descriptions short: probabile, not left out
    (only,) = lc.select(rows, paese="giamaica")
    assert only["esportato"] == "74004.00" and only["grado_dogane"] == "probabile"


def test_only_licences_a_country_can_still_take_are_said_to_be_unlisted(rows):
    assert lc.unlisted("giamaica") == 0  # B7 prints one licence there, and it is given
    many = sum(r["paesi_possibili"].endswith(" paesi") for r in rows)
    assert 0 < lc.unlisted("Francia") < many


def test_a_country_spelled_another_way_is_still_the_same_country(rows, tmp_path):
    other = tmp_path / "armtrace.sqlite"
    other.write_bytes(DB.read_bytes())
    with lc.sqlite3.connect(other) as db:  # as if MEF II spelled every country its own way
        changed = db.execute("UPDATE mef_ii SET utilizzatore_finale = 'MEF ' || utilizzatore_finale "
                             "WHERE id_nazione IS NOT NULL AND utilizzatore_finale IS NOT NULL").rowcount
    assert changed > 100
    assert lc.build(other, 2025) == rows


def test_a_country_is_chosen_by_any_of_its_spellings(rows):
    assert lc.select(rows, paese="Regno Unito")
    assert lc.select(rows, paese="gran bretagna") == lc.select(rows, paese="Regno Unito")


def guard_in(tmp_path):
    """The hooks, reading a licence table of our own."""
    spec = importlib.util.spec_from_file_location("guard", ROOT / ".claude" / "hooks" / "guard.py")
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    guard.ROOT = tmp_path
    (tmp_path / "Out" / "2025").mkdir(parents=True)
    (tmp_path / "Out" / "2025" / "autorizzazioni-paese.tsv").write_text(
        "operatore\tpaese\nBATTAGGION S.P.A.\tGRECIA\nBENELLI ARMI S.p.A.\t\n", encoding="utf-8")
    return guard


def turn(tmp_path, answer, command="python3 tools/licence_countries.py 2025 --azienda battaggion"):
    call = {"type": "tool_use", "id": "1", "name": "Bash", "input": {"command": command}}
    path = tmp_path / "transcript.jsonl"
    path.write_text(json.dumps({"type": "assistant", "message": {"content": [call]}}) + "\n", encoding="utf-8")
    return {"transcript_path": str(path), "last_assistant_message": answer}


def test_a_deduced_country_is_not_given_without_its_degree(tmp_path, capsys):
    guard = guard_in(tmp_path)
    bare = "La licenza di Battaggion va in Grecia."
    assert guard.degree_said(turn(tmp_path, bare)) == 2
    assert "grado" in capsys.readouterr().err
    assert guard.degree_said(turn(tmp_path, bare + " Grado debole.")) == 0
    assert guard.degree_said(turn(tmp_path, "Battaggion: non determinato, forse Grecia.")) == 0
    # a country with no licence of that company beside it, or no analysis run: nothing to say
    assert guard.degree_said(turn(tmp_path, "La Grecia ha 16 autorizzazioni.")) == 0
    assert guard.degree_said(turn(tmp_path, bare, command="ls tools/licence_countries.py")) == 0


def test_a_changed_analysis_is_linted_and_tested_at_the_end_of_the_turn(tmp_path, monkeypatch):
    guard, ran = guard_in(tmp_path), []

    def run(cmd, **_):
        ran.append(cmd)
        changed = cmd[0] == "git" and "tools/licence_countries.py" in cmd
        return subprocess.CompletedProcess(cmd, 0, " M tools/licence_countries.py" if changed else "", "")

    monkeypatch.setattr(guard.subprocess, "run", run)
    assert guard.licence_checks() == 0
    assert [c[2] for c in ran[1:]] == ["ruff", "pytest"]
    assert "tests/test_licence_countries.py" in ran[-1]
