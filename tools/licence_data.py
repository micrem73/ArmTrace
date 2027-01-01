"""What tools/licence_proofs.py reads from the database: MAE's licences (A1, A4) and country
totals (B7, B6), MEF II's payments by authorisation number, Customs' rows (M) and totals (M2).
Nothing here says which country a licence went to."""
import collections
import csv
import sqlite3  # noqa: F401  re-exported for the callers
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "mcp_server"))

import armtrace_mcp as mcp  # noqa: E402  `grade`, as `collega` links Customs rows

from lib.layout import year_dir  # noqa: E402, F401

# The first licence number of each year's applications: below, the licence is as a rule an
# earlier year's; from a later year's first number on, it is never this year's. A year not
# in the file gets its number from its own exact payments (`first_number`) and is added; a
# number already there is never computed again, so a person can correct it.
NUMBERS = ROOT / "lib" / "data" / "licence-numbers.tsv"
BAND = 500      # licence numbers counted together
ENOUGH_PAID = 10  # exact payments in the fullest band, below which nothing is told


def read_numbers(path=NUMBERS):
    if not path.exists():
        return {}
    with open(path, encoding="utf-8", newline="") as f:
        return {int(r["year"]): int(r["first_number"]) for r in csv.DictReader(f, delimiter="\t")}


def write_numbers(numbers, path=NUMBERS):
    path.write_text("year\tfirst_number\n" + "".join(f"{y}\t{n}\n" for y, n in sorted(numbers.items())),
                    encoding="utf-8")


NEW_NUMBER = read_numbers()


def first_number(numbers):
    """From the numbers of payments equal to a licence of the same year: the start of the run
    of bands, up to the fullest one, that each hold at least a third of it. Earlier years'
    numbers match only here and there. None where the payments are too few to tell."""
    bands = collections.Counter(n // BAND * BAND for n in numbers)
    if not bands or max(bands.values()) < ENOUGH_PAID:
        return None
    band = max(bands, key=lambda b: (bands[b], -b))
    enough = bands[band] / 3
    while bands[band - BAND] >= enough:
        band -= BAND
    return band


def number_of(licences, paid, earlier=()):
    """`first_number` of one year: only payments whose amount one licence of the company has,
    and no licence of an `earlier` year, which could be the one paid."""
    values = collections.Counter((a["firm"], a["value"]) for a in licences)
    old = {(a["firm"], a["value"]) for a in earlier}
    return first_number([p["number"] for p in paid if p["paid"] > 0
                         and values[p["firm"], p["paid"]] == 1 and (p["firm"], p["paid"]) not in old])


def add_numbers(data, pays, numbers):
    """Completes `numbers` {year: first number} for the years of `data`; returns those added."""
    added = {}
    for year in sorted(set(data) - set(numbers)):
        found = number_of(data[year][0], [p for p in pays if p["year"] == year],
                          [a for y in data if y < year for a in data[y][0]])
        if found is None:
            raise SystemExit(f"{year}: pagamenti esatti troppo pochi per il primo numero di "
                             f"autorizzazione: scrivilo in {NUMBERS.relative_to(ROOT)}")
        numbers[year] = added[year] = found
    ordered = [numbers[y] for y in sorted(numbers)]
    if ordered != sorted(set(ordered)):
        raise SystemExit(f"primi numeri non crescenti con gli anni: {dict(sorted(numbers.items()))}; "
                         f"correggi {NUMBERS.relative_to(ROOT)}")
    return added


def net_of_refunds(paid):
    """The payments of one number, a year each and in order, less what was given back: a
    refund takes from the latest payments before it. One with nothing before it (paid in a
    year not imported) takes nothing."""
    left = []
    for p in paid:
        if p["paid"] > 0:
            left.append(dict(p))
            continue
        back = -p["paid"]
        for q in reversed(left):
            taken = min(back, q["paid"])
            if taken:
                q["paid"] -= taken
                q["refunded"] = True
                back -= taken
    return [q for q in left if q["paid"] > 0]


def cents(value):
    return round(100 * (value or 0))


def money(value):
    return f"{value / 100:.2f}"


def query(db, sql, *args):
    return [dict(r) for r in db.execute(sql, args)]


def authorisations(db, table, year):
    (rule,), = db.execute("SELECT DISTINCT sum_sql FROM column_def WHERE sql_table = ? AND col = 'euro' "
                          "AND year = ?", (table, year))
    out = {}
    for r in query(db, f'SELECT *, {rule} AS counted FROM "{table}" WHERE year = ? ORDER BY row_ord', year):
        a = out.setdefault(r["riga_autorizzazione"], {
            "id": (year, r["riga_autorizzazione"]), "year": year, "firm": r["id_ditta"], "name": r["operatore"],
            "date": r["data"], "value": 0, "customs_value": 0, "cats": set(), "materials": [],
            "items_rows": [], "goods": [], "programme": None, "file": r["source_file"], "page": r["pdf_page"]})
        a["value"] += cents(r["counted"])
        a["customs_value"] += cents(r["val_fini_dog"])
        a["cats"] |= {r["cat"]} - {None}
        a["materials"].append((r["materiale_oggetto_del_contratto"] or "", r["qta_raw"] or ""))
        if r["tipo"] == "01":  # goods: technology, services and spares do not pass Customs as such
            a["goods"].append((r["materiale_oggetto_del_contratto"] or "", r["qta"]))
        a["items_rows"].append((r["riga_importo"], r["materiale_oggetto_del_contratto"],
                                r["ammontare"], r["valuta"]))
        a["programme"] = a["programme"] or r.get("cooperazione")
    return list(out.values())


def split_cooperation(all_, coop):
    """Mark A1's licences that A4 lists again, with their programme (A4 prints it)."""
    def key(a):
        return (a["firm"], a["date"], a["value"], a["customs_value"], tuple(sorted(m for m in a["materials"] if any(m))))  # A4 has a row with neither

    left = collections.defaultdict(list)
    for a in coop:
        left[key(a)].append(a["programme"])
    for a in all_:
        if left[key(a)]:
            a["programme"] = left[key(a)].pop(0) or "(programma non letto)"
    missing = sum(map(len, left.values()))
    if missing:
        raise SystemExit(f"{missing} licenze di MAE A4 non si ritrovano in A1")


def one_name(spelt, ident, printed):
    """The name a nation goes by here: the first spelling met of its `id_nazione`, so B7's
    over B6's and MEF II's. A label with no id (PAESI NATO) stays as printed."""
    return spelt.setdefault(ident, printed) if ident else printed


def totals(db, year, spelt=None):
    """(B7 {country: totals}, B6 {country: totals}); a B6 item is (programme, category)."""
    spelt = {} if spelt is None else spelt
    out = []
    for table in ("mae_b7", "mae_b6"):
        countries, names, programme = {}, {}, None
        for r in query(db, f"SELECT * FROM {table} WHERE year = ? ORDER BY row_ord", year):
            if r["paese_di_destinazione"]:
                name = one_name(spelt, r["id_nazione"], r["paese_di_destinazione"])
                names[r["riga_paese"]] = name
                countries[name] = {
                    "n": int(r["n_aut"]), "value": cents(r["valore_euro"]), "items": set(),
                    "file": r["source_file"], "page": r["pdf_page"]}
                programme = None
            country = countries[names[r["riga_paese"]]]
            if table == "mae_b7":
                if r["cat"]:
                    country["items"].add(r["cat"])
            elif r["cat_descrizione_categoria_materiali"]:
                programme = r["prog_cooperazione"] or programme  # printed once per block
                country["items"].add((programme, r["cat_descrizione_categoria_materiali"][:3]))
        out.append(countries)
    return out


def check_totals(licences, countries, table):
    n, value = sum(c["n"] for c in countries.values()), sum(c["value"] for c in countries.values())
    have = sum(a["value"] for a in licences)
    if len(licences) != n or abs(have - value) > 10:
        raise SystemExit(f"{table}: {n} licenze per {money(value)}, A1 ne ha {len(licences)} "
                         f"per {money(have)}: l'incrocio non è ben posto")


def payments(db, year, spelt=None):
    """Sales paid, per company, licence number and country (MEF II)."""
    spelt = {} if spelt is None else spelt
    rows = query(db, "SELECT * FROM mef_ii WHERE year = ? ORDER BY row_ord", year)
    head = {r["row_ord"]: r for r in rows}
    paid, page = collections.Counter(), {}
    for r in rows:
        h = head[r["riga_autorizzazione"]]
        if r["causale"] != mcp.TRANSACTION or h["numero_autorizzazione"] is None or h["id_ditta"] is None:
            continue
        key = (h["id_ditta"], int(h["numero_autorizzazione"]),
               one_name(spelt, h["id_nazione"], h["utilizzatore_finale"]))
        paid[key] += cents(r["totale"])
        page.setdefault(key, (r["source_file"], r["pdf_page"]))
    return [{"year": year, "firm": f, "number": n, "country": c, "paid": v, "file": page[f, n, c][0],
             "page": page[f, n, c][1]} for (f, n, c), v in sorted(paid.items(), key=str)]


def of_year(db, year, spelt):
    """(licences, B7, B6) of one year, checked against each other."""
    licences = authorisations(db, "mae_a1", year)
    split_cooperation(licences, authorisations(db, "mae_a4", year))
    b7, b6 = totals(db, year, spelt)
    plain = [a for a in licences if not a["programme"]]
    coop = [a for a in licences if a["programme"]]
    check_totals(plain, b7, f"MAE B7 {year}")
    check_totals(coop, b6, f"MAE B6 {year}")
    for a in licences:
        a["items"] = frozenset((a["programme"], c) for c in a["cats"]) if a["programme"] \
            else frozenset(a["cats"])
    return licences, b7, b6


def customs(db, licences):
    """{licence id: {year: exported}} for the licences a Customs contract is surely of (`forte`:
    same amount and text): M rows whose best matches are all one licence's items, among the
    licences of the row's year and of the years before. A row with exports of previous years is
    never of its own year's licences."""
    by_firm = collections.defaultdict(list)
    for a in licences:
        head = {row: (value, currency)
                for row, (_, _, value, currency) in enumerate(a["items_rows"], a["id"][1])
                if value is not None}
        for riga, material, _, _ in a["items_rows"]:
            by_firm[a["firm"]].append((a["id"], material, head.get(riga)))
    got = collections.defaultdict(list)
    for r in query(db, "SELECT * FROM dog_a1c2_m ORDER BY year, row_ord"):
        amount = (r["ammontare_in_valuta"], r["codice_valuta"])
        graded = [(mcp.grade(amount[0] is not None and amount == value,
                             r["materiale_oggetto_del_contratto"], material), ident)
                  for ident, material, value in by_firm[r["id_ditta"]]
                  if ident[0] < r["year"] or (ident[0] == r["year"] and not r["utilizzo_anni_precedenti_euro"])]
        best = min((g for g, _ in graded if g), key=mcp.GRADES.index, default=None)
        same = {ident for g, ident in graded if g == best}
        if best and len(same) == 1:
            got[same.pop()].append((best, cents(r["stato_avanzamento_annuale_euro"]), r["year"]))
    out = {}
    for ident, rows in got.items():
        mine = [r for r in rows if r[0] != "debole"]  # forte and probabile: one contract's lines
        if mine and all(r[0] == "forte" for r in mine):
            by_year = collections.Counter()
            for _, value, year in mine:
                by_year[year] += value
            out[ident] = dict(by_year)
    return out


def customs_totals(db, spelt):
    """{year: {country: what Customs says left for it}} (M2, which adds up to M)."""
    out = collections.defaultdict(collections.Counter)
    for r in query(db, "SELECT year, id_nazione, stato_avanzamento_annuale_euro AS euro FROM dog_a1c2_m2"):
        out[r["year"]]  # a year with the table: a country it does not print received nothing
        if r["id_nazione"] in spelt:
            out[r["year"]][spelt[r["id_nazione"]]] += cents(r["euro"])
    return out
