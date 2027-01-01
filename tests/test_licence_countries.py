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


def licence(ident, euro, cats=("001",), firm=1, date="2025-06-01", year=2025):
    return {"id": ident, "year": year, "firm": firm, "date": date, "value": euro * 100, "items": frozenset(cats)}


def country(n, euro, cats=("001",)):
    return {"n": n, "value": euro * 100, "items": frozenset(cats)}


def payment(firm, number, name, euro, year=2025):
    return {"year": year, "firm": firm, "number": number, "country": name, "paid": euro * 100}


def both_years(name="X"):
    return {y: {name: [country(1, 1000)]} for y in (2024, 2025)}


def test_a_later_year_pays_an_earlier_licence():
    cands = [licence(1, 1000, date="2024-06-01", year=2024)]
    links, _ = lc.payment_links([payment(1, 95000, "X", 1000)], cands, both_years())
    assert links[1][0]["grade"] == "forte" and links[1][0]["years"] == (2025,)
    # the instalments of two years make the licence together
    paid = [payment(1, 95000, "X", 400, 2024), payment(1, 95000, "X", 600)]
    links, _ = lc.payment_links(paid, cands, both_years())
    assert links[1][0]["grade"] == "forte" and links[1][0]["years"] == (2024, 2025)


def test_a_payment_two_years_could_have_received_links_neither():
    cands = [licence(1, 1000, date="2024-06-01", year=2024), licence(2, 1000)]
    assert lc.payment_links([payment(1, 95000, "X", 1000)], cands, both_years())[0] == {}
    # a number of 2025's applications is never a 2024 licence's, nor is an earlier payment
    assert list(lc.payment_links([payment(1, 100000, "X", 1000)], cands, both_years())[0]) == [2]
    assert list(lc.payment_links([payment(1, 95000, "X", 1000, 2024)], cands, both_years())[0]) == [1]


def test_two_numbers_that_part_pay_one_licence_link_neither():
    cands = [licence(1, 1000)]
    paid = [payment(1, 100100, "X", 300), payment(1, 100200, "X", 200)]
    assert lc.payment_links(paid, cands, {2025: {"X": [country(1, 1000)]}})[0] == {}


def test_quantities_are_compared_material_by_material():
    def line(row, material, qty, amount=100):
        return {"year": 2025, "row_ord": row, "id_ditta": 1, "codice_valuta": "EUR",
                "ammontare_in_valuta": amount, "materiale_oggetto_del_contratto": material, "quantita": qty}

    goods = [("POMPA TIPO A", 7), ("VALVOLA TIPO B", 2)]
    lines = [line(1, "POMPA TIPO A", 5), line(2, "ALTRA DICITURA", 4), line(3, "POMPA TIPO A", 9, amount=50)]
    # the other line of the contract is told, never counted; another contract is neither
    assert lc.compare(goods, lines[:1], lines) == ([("POMPA TIPO A", 7, 5)], 4)
    assert lc.compare(goods, [lines[1]], lines) == ([], 9)


def test_the_first_number_is_where_the_exact_payments_become_many():
    old = [90000] * 3 + [93500] * 5
    new = [94000] * 12 + [94500] * 30 + [95000] * 20 + [99000] * 4
    assert lc.first_number(old + new) == 94000
    assert lc.first_number(old) is None


def test_the_stored_numbers_are_the_ones_the_payments_give(rows):
    db = lc.sqlite3.connect(f"{DB.as_uri()}?mode=ro", uri=True)
    db.row_factory = lc.sqlite3.Row
    earlier = []
    for year, number in sorted(lc.read_numbers().items()):
        licences = lc.authorisations(db, "mae_a1", year)
        assert lc.number_of(licences, lc.payments(db, year), earlier) == number, year
        earlier += licences
    db.close()


def test_a_payment_an_earlier_licence_also_matches_does_not_tell_the_number():
    new = [licence(i, 1000 + i) for i in range(12)]
    paid = [payment(1, 99000 + i, "X", 1000 + i) for i in range(12)]
    assert lc.number_of(new, paid) == 99000
    old = [licence(100 + i, 1000 + i, year=2024) for i in range(3)]
    assert lc.number_of(new, paid, old) is None  # nine clear payments are too few


def test_a_licence_has_one_mef_number():
    cands = [licence(1, 1000)]
    totals = {2025: {"X": [country(1, 1000)]}}
    # two numbers paid it in full: one of them is another licence's
    old_and_new = [payment(1, 90000, "X", 1000), payment(1, 100200, "X", 1000)]
    links, _ = lc.payment_links(old_and_new, cands, totals)
    assert [(x["number"], x["grade"]) for x in links[1]] == [(100200, "probabile")]
    two_new = [payment(1, 100100, "X", 1000), payment(1, 100200, "X", 1000)]
    assert lc.payment_links(two_new, cands, totals)[0] == {}


def test_a_refund_takes_back_what_was_paid_before_it():
    cands = [licence(1, 1000, date="2024-06-01", year=2024)]
    paid = payment(1, 95000, "X", 1000, 2024)
    # all of it given back the year after: the number paid nothing
    assert lc.payment_links([paid, payment(1, 95000, "X", -1000)], cands, both_years())[0] == {}
    # a part given back: what is left is a part payment, no longer the whole value
    links, _ = lc.payment_links([paid, payment(1, 95000, "X", -100)], cands, both_years())
    assert [(x["grade"], x["paid"]) for x in links[1]] == [("debole", 90000)]
    assert "rimbors" in links[1][0]["why"]
    # a refund of money paid before the years imported takes nothing from a later payment
    links, _ = lc.payment_links([payment(1, 95000, "X", -50, 2024), payment(1, 95000, "X", 1000)],
                                cands, both_years())
    assert links[1][0]["grade"] == "forte" and links[1][0]["paid"] == 100000


def customs_line(year, before):
    db = lc.sqlite3.connect(":memory:")
    db.row_factory = lc.sqlite3.Row
    db.execute("CREATE TABLE dog_a1c2_m (year, row_ord, source_file, pdf_page, id_ditta, codice_valuta, "
               "ammontare_in_valuta, materiale_oggetto_del_contratto, quantita, "
               "stato_avanzamento_annuale_euro, utilizzo_anni_precedenti_euro)")
    db.execute("INSERT INTO dog_a1c2_m VALUES (?, 1, 'v', 1, 1, 'EUR', 1000, 'POMPA', 1, 500, ?)", (year, before))
    return db


def test_a_licence_of_the_year_has_nothing_exported_the_years_before():
    def of(year):
        return {"id": (year, 1), "firm": 1, "goods": [], "items_rows": [(1, "POMPA", 1000, "EUR")]}

    assert list(lc.customs(customs_line(2025, 0), [of(2025)])) == [(2025, 1)]
    assert lc.customs(customs_line(2025, 300), [of(2025)]) == {}
    assert list(lc.customs(customs_line(2025, 300), [of(2024)])) == [(2024, 1)]


def exported(paese, degree, **by_year):
    years = {int(y[1:]): cents * 100 for y, cents in by_year.items()}
    return {"paese": paese, "grado_dogane": degree, "by_year": years, "prova": "p", "operatore": "F",
            "data": "d", "euro": "1.00", "esportato": "x", "anni_dogane": "x", "quantita": "x",
            "quantita_non_attribuita": "x", "url_dogane": "x"}


def test_a_country_cannot_get_more_exports_than_customs_prints_for_it():
    rows = [exported("X", "forte", y2025=60), exported("X", "debole", y2025=50), exported("Y", "forte", y2025=9)]
    gone = lc.hold_to_customs(rows, {2025: {"X": 7000, "Y": 900}})
    # the weaker link goes first; what is left fits
    assert [r["esportato"] for r in rows] == ["x", "", "x"] and len(gone) == 1
    assert rows[1]["paese"] == "X" and "M2" in rows[1]["prova"]
    # a country M2 does not print received nothing; two years are checked apart
    rows = [exported("Z", "forte", y2024=1, y2025=1)]
    assert lc.hold_to_customs(rows, {2024: {"Z": 100}, 2025: {}}) and rows[0]["esportato"] == ""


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
    payments = [payment(1, 100100, "X", 1000)]
    links, refused = lc.payment_links(payments, cands, {2025: {"X": [country(1, 5, ("010",))]}})
    assert links == {} and len(refused) == 1
    links, refused = lc.payment_links(payments, cands, {2025: {"X": [country(1, 5, ("003",))]}})
    assert links[1][0]["grade"] == "forte" and refused == []


def test_an_old_number_and_a_part_payment_are_weaker():
    cands = [licence(1, 1000), licence(2, 7000, ("018",), firm=2)]
    countries = {"X": [country(1, 1000)], "Y": [country(1, 7000, ("018",))]}
    payments = [payment(1, 90000, "X", 1000), payment(2, 100200, "Y", 3500)]
    links, _ = lc.payment_links(payments, cands, {2025: countries})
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


def test_exports_count_every_row_that_is_surely_or_probably_the_licence():
    def line(row, material):
        db.execute("INSERT INTO dog_a1c2_m VALUES (2025, ?, 'v', 1, 1, 'EUR', 1000, ?, 1, 200, 0)", (row, material))

    db = customs_line(2025, 0)  # POMPA, 500
    line(2, "POMPA TIPO A SERIE SPECIALE CON RICAMBI")
    licences = [{"id": (2025, 1), "firm": 1, "goods": [],
                 "items_rows": [(1, "POMPA", 1000, "EUR"),
                                (1, "POMPA TIPO A SERIE SPECIALE CON RICAMBI E ATTREZZI", None, None)]}]
    degree, cents, *_ = lc.customs(db, licences)[2025, 1]
    assert (degree, cents) == ("probabile", 70000)  # one description cut short: not left out


def test_an_export_customs_places_elsewhere_is_withdrawn(rows):
    # M2 prints no Jamaica: the Customs rows linked to its one licence were another's
    (only,) = lc.select(rows, paese="giamaica")
    assert only["esportato"] == "" and "M2" in only["prova"]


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
