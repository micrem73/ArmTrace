"""tools/licence_proofs.py: what the country totals prove. A test here fails when a licence is
called certain while another assignment also meets the totals."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import licence_countries as lc  # noqa: E402
import licence_proofs as lp  # noqa: E402


def licences(*euros, cats=("001",)):
    return [{"id": i, "year": 2025, "firm": 1, "date": "2025-06-01", "value": e * 100, "items": frozenset(cats)}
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


def test_the_solver_proves_what_bounds_do_not():
    pytest.importorskip("ortools")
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


def test_a_country_ruled_out_leaves_the_payment_to_the_other_licence():
    cands = licences(1000, 1000)
    totals = {2025: {"X": [country(1, 1000)], "Y": [country(1, 1000)]}}
    paid = [{"year": 2025, "firm": 1, "number": 100100, "country": "X", "paid": 100000}]
    assert lc.payment_links(paid, cands, totals)[0] == {}
    assert list(lc.payment_links(paid, cands, totals, {0: {"Y"}})[0]) == [1]


def test_a_proven_country_is_never_withdrawn():
    rows = [{"paese": "X", "grado": g, "cents": 100, "programma": "", "operatore": "F", "data": "d",
             "euro": "1.00", "prova": "p"} for g in ("certo", "forte", "debole")]
    lc.hold_to_the_totals(rows, {"X": country(1, 1)}, {})
    assert [r["paese"] for r in rows] == ["X", "", ""]
