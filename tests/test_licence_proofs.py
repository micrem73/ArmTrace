"""tools/licence_proofs.py: what the country totals prove. A test here fails when a licence is
called certain while another assignment also meets the totals."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import licence_data as ld  # noqa: E402
import licence_proofs as lp  # noqa: E402

DB = ROOT / "site" / "armtrace.sqlite"


def licence(ident, euro, cats=("001",), firm=1, date="2025-06-01", year=2025):
    return {"id": ident, "year": year, "firm": firm, "date": date, "value": euro * 100, "items": frozenset(cats)}


def payment(firm, number, name, euro, year=2025):
    return {"year": year, "firm": firm, "number": number, "country": name, "paid": euro * 100}


def licences(*euros, cats=("001",)):
    return [{"id": i, "year": 2025, "firm": 1, "value": e * 100, "items": frozenset(cats)}
            for i, e in enumerate(euros)]


def country(n, euro, cats=("001",)):
    return {"n": n, "value": euro * 100, "items": frozenset(cats)}


def proven(countries, cands, solver=False):
    got, _, _ = lp.certain(countries, cands, "B6", solver)
    return {k: c for k, (c, _) in got.items()}


def test_number_and_sum_decide():
    # X's two make 30: 100 is too much; a licence of no value counts among them
    assert proven({"X": country(2, 30), "Y": country(1, 100)}, licences(10, 20, 100)) == {0: "X", 1: "X", 2: "Y"}
    assert proven({"X": country(1, 10), "Y": country(2, 100)}, licences(10, 100, 0)) == {0: "X", 1: "Y", 2: "Y"}


def test_two_ways_of_meeting_the_totals_prove_nothing():
    assert proven({"X": country(1, 10), "Y": country(1, 10)}, licences(10, 10)) == {}


def test_totals_that_cannot_be_met_prove_nothing():
    got, can, notes = lp.certain({"X": country(2, 500)}, licences(10, 20), "B7")
    assert got == {} and can == {} and "nessuna certezza" in notes[0]


def test_the_solver_proves_what_bounds_do_not(monkeypatch):
    pytest.importorskip("ortools")
    monkeypatch.setattr(lp, "MAX_GROUP", 0)  # the group search would prove this one by itself
    # only 1000 + 1500 + 1600 make X's 4100, but each amount alone is between the least and the most
    countries, cands = {"X": country(3, 4100), "Y": country(3, 4000)}, licences(1000, 1100, 1200, 1500, 1600, 1700)
    assert proven(countries, cands) == {}
    assert proven(countries, cands, solver=True) == {0: "X", 1: "Y", 2: "Y", 3: "X", 4: "X", 5: "Y"}


def test_an_end_user_fixes_its_licence_and_what_follows():
    countries, cands = {"X": country(1, 10), "Y": country(1, 10)}, licences(10, 10)
    got, _, _ = lp.certain(countries, cands, "B7", links={0: "Y"})
    assert {k: c for k, (c, _) in got.items()} == {0: "Y", 1: "X"}
    assert "MEF" in got[0][1] and "MEF" in got[1][1]


def test_an_end_user_the_totals_cannot_hold_is_told_and_left_out():
    countries, cands = {"X": country(1, 10), "Y": country(1, 20)}, licences(10, 20)
    got, _, notes = lp.certain(countries, cands, "B7", links={0: "Y"})
    assert {k: c for k, (c, _) in got.items()} == {0: "X", 1: "Y"} and "non usato" in notes[0]


def test_links_to_a_country_that_do_not_make_its_total_are_all_left_out():
    # two licences paid to X, which prints two for much more: which link is wrong is not told
    countries = {"X": country(2, 500), "Y": country(2, 30)}
    got, _, notes = lp.certain(countries, licences(10, 20, 200, 300), "B7", links={0: "X", 1: "X"})
    assert {k: c for k, (c, _) in got.items()} == {0: "Y", 1: "Y", 2: "X", 3: "X"} and len(notes) == 2


def test_a_country_cannot_take_more_exports_than_customs_prints_for_it():
    countries, cands = {"X": country(1, 10), "Y": country(1, 10)}, licences(10, 10)
    # licence 0 exported 8: X says 5 left for it, Y says 9
    got, _, _ = lp.certain(countries, cands, "B7", caps={(2025, "X"): 500, (2025, "Y"): 900},
                           exports={2025: {0: 800}})
    assert {k: c for k, (c, _) in got.items()} == {0: "Y", 1: "X"}
    # more than any country has: the link is another licence's, and is told
    got, _, notes = lp.certain(countries, cands, "B7", caps={(2025, "X"): 500, (2025, "Y"): 500},
                               exports={2025: {0: 800}})
    assert got == {} and "non usato" in notes[0]


def test_every_mef_number_is_one_licence_and_only_one():
    can = {0: {"X", "Y"}, 1: {"X", "Y"}, 2: {"X"}}
    # number 5 can only be licence 1, which leaves licence 0 to number 6
    taken, refused = lp.place_numbers({(1, 5): ("Y", [1]), (1, 6): ("X", [0, 1])}, can)
    assert taken == {1: (1, 5), 0: (1, 6)} and refused == set()
    # three numbers for two licences: which one has none is not told, all are refused
    taken, refused = lp.place_numbers({(1, n): ("X", [0, 1]) for n in (5, 6, 7)}, can)
    assert taken == {} and refused == {(1, 5), (1, 6), (1, 7)}


def test_the_solver_counts_the_mef_numbers():
    pytest.importorskip("ortools")
    # two equal licences, two countries: the totals say nothing; one number for X of licence 0 or 2
    countries, cands = {"X": country(1, 10), "Y": country(2, 20)}, licences(10, 10, 10)
    got, _, _ = lp.certain(countries, cands, "B6", True, numbers={(1, 5): ("X", [0])})
    assert {k: c for k, (c, _) in got.items()} == {0: "X", 1: "Y", 2: "Y"}


def test_one_group_of_four_or_fewer_that_alone_makes_a_total_is_proved():
    countries, cands = {"X": country(2, 30), "Y": country(2, 99)}, licences(10, 20, 30, 40, 55, 0)
    # 30 alone (with a licence of no value) and 10 + 20 both make X's 30: nothing is told
    assert lp.by_groups(countries, cands, lp.domains(countries, cands)[0]) is False
    countries, cands = {"X": country(2, 6912)}, licences(1234, 5678, 99999)
    can = {a["id"]: {"X", "Y"} for a in cands}
    assert lp.by_groups(countries, cands, can) and (can[0], can[1]) == ({"X"}, {"X"})


def test_equal_amounts_alone_link_no_number_to_a_licence():
    # a payment of 10 may be an instalment of the licence of 20: both are left open
    assert lp.place_numbers({(1, 5): ("X", [0, 1])}, {0: {"X", "Y"}, 1: {"X", "Y"}}) == ({}, set())


def test_a_refund_takes_back_what_was_paid_before_it():
    paid = [payment(1, 95000, "X", 1000, 2024), payment(1, 95000, "X", -100)]
    assert [p["paid"] for p in ld.net_of_refunds(paid)] == [90000]
    assert ld.net_of_refunds([paid[0], payment(1, 95000, "X", -1000)]) == []
    assert [p["paid"] for p in ld.net_of_refunds([payment(1, 95000, "X", -50, 2024),
                                                 payment(1, 95000, "X", 1000)])] == [100000]


def test_the_first_number_is_where_the_exact_payments_become_many():
    old = [90000] * 3 + [93500] * 5
    new = [94000] * 12 + [94500] * 30 + [95000] * 20 + [99000] * 4
    assert ld.first_number(old + new) == 94000
    assert ld.first_number(old) is None


def test_the_stored_numbers_are_the_ones_the_payments_give(rows):
    db = ld.sqlite3.connect(f"{DB.as_uri()}?mode=ro", uri=True)
    db.row_factory = ld.sqlite3.Row
    earlier = []
    for year, number in sorted(ld.read_numbers().items()):
        licences = ld.authorisations(db, "mae_a1", year)
        assert ld.number_of(licences, ld.payments(db, year), earlier) == number, year
        earlier += licences
    db.close()


def test_a_payment_an_earlier_licence_also_matches_does_not_tell_the_number():
    new = [licence(i, 1000 + i) for i in range(12)]
    paid = [payment(1, 99000 + i, "X", 1000 + i) for i in range(12)]
    assert ld.number_of(new, paid) == 99000
    old = [licence(100 + i, 1000 + i, year=2024) for i in range(3)]
    assert ld.number_of(new, paid, old) is None  # nine clear payments are too few


@pytest.fixture(scope="module")
def rows():
    if not DB.exists():
        pytest.skip("site/armtrace.sqlite missing: python3 tools/build_site.py")
    return lp.build(DB, 2025, solver=False)[0]


def test_every_licence_is_there_once_certain_or_not_determined(rows):
    assert len(rows) == 2576 and sum(not r["programma"] for r in rows) == 2292
    for r in rows:
        assert r["grado"] in (lp.CERTAIN, lp.UNKNOWN), r
        assert bool(r["paese"]) == (r["grado"] == lp.CERTAIN) == bool(r["prova"]), r
        assert not (r["paese"] and r["paesi_possibili"]), r
        assert not r["numero_mef"] or r["paese"], r
        assert "#page=" in r["url_a1"]


def test_no_country_receives_more_than_it_prints(rows):
    db = ld.sqlite3.connect(f"{DB.as_uri()}?mode=ro", uri=True)
    db.row_factory = ld.sqlite3.Row
    for coop, countries in zip((False, True), ld.totals(db, 2025)):
        for name, total in countries.items():
            mine = [r for r in rows if r["paese"] == name and bool(r["programma"]) == coop]
            assert len(mine) <= total["n"], name
            assert sum(round(100 * float(r["euro"])) for r in mine) <= total["value"] + 5, name
    db.close()


def test_two_runs_give_the_same_rows(rows):
    assert lp.build(DB, 2025, solver=False)[0] == rows


def test_licences_are_chosen_by_country_material_and_company(rows):
    names = {"gran bretagna": "REGNO UNITO"}
    assert lp.select(rows, names, paese="gran bretagna") == lp.select(rows, names, paese="Regno Unito") != []
    assert all("MISCELATORE" in r["materiali"] for r in lp.select(rows, names, materiale="miscelatore"))
    assert all("PRAVISANI" in r["operatore"] for r in lp.select(rows, names, azienda="pravisani"))
    assert lp.select(rows, names, paese="atlantide") == []
    assert all(r["paese"] != "NIGERIA" for r in lp.select(rows, names, paese="niger"))


def guard_in(tmp_path):
    """The hooks, reading a licence table of our own."""
    spec = importlib.util.spec_from_file_location("guard", ROOT / ".claude" / "hooks" / "guard.py")
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    guard.ROOT = tmp_path
    (tmp_path / "Out" / "2025").mkdir(parents=True)
    (tmp_path / "Out" / "2025" / "autorizzazioni-certe.tsv").write_text(
        "operatore\tpaese\nBATTAGGION S.P.A.\tGRECIA\nBENELLI ARMI S.p.A.\t\n", encoding="utf-8")
    return guard


def turn(tmp_path, answer, command="python3 tools/licence_proofs.py 2025 --azienda battaggion"):
    call = {"type": "tool_use", "id": "1", "name": "Bash", "input": {"command": command}}
    path = tmp_path / "transcript.jsonl"
    path.write_text(json.dumps({"type": "assistant", "message": {"content": [call]}}) + "\n", encoding="utf-8")
    return {"transcript_path": str(path), "last_assistant_message": answer}


def test_a_deduced_country_is_not_given_without_its_degree(tmp_path, capsys):
    guard = guard_in(tmp_path)
    bare = "La licenza di Battaggion va in Grecia."
    assert guard.degree_said(turn(tmp_path, bare)) == 2
    assert "grado" in capsys.readouterr().err
    assert guard.degree_said(turn(tmp_path, bare + " Grado certo.")) == 0
    assert guard.degree_said(turn(tmp_path, "Battaggion: non determinato, forse Grecia.")) == 0
    # a country with no licence of that company beside it, or no analysis run: nothing to say
    assert guard.degree_said(turn(tmp_path, "La Grecia ha 16 autorizzazioni.")) == 0
    assert guard.degree_said(turn(tmp_path, bare, command="ls tools/licence_proofs.py")) == 0


def test_a_changed_analysis_is_linted_and_tested_at_the_end_of_the_turn(tmp_path, monkeypatch):
    guard, ran = guard_in(tmp_path), []

    def run(cmd, **_):
        ran.append(cmd)
        changed = cmd[0] == "git" and "tools/licence_proofs.py" in cmd
        return subprocess.CompletedProcess(cmd, 0, " M tools/licence_proofs.py" if changed else "", "")

    monkeypatch.setattr(guard.subprocess, "run", run)
    assert guard.licence_checks() == 0
    assert [c[2] for c in ran[1:]] == ["ruff", "pytest"]
    assert "tests/test_licence_proofs.py" in ran[-1]
