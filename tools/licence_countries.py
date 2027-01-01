#!/usr/bin/env python3
"""Which country each licence of MAE A1 went to, deduced, with a degree and its reason.

    python3 tools/licence_countries.py 2025     # needs site/armtrace.sqlite
    python3 tools/licence_countries.py 2024 2025 --azienda battaggion
    python3 tools/licence_countries.py 2025 --paese cipro --azienda fiocchi

--paese, --numero (MEF licence number), --materiale and --azienda print the licences chosen,
with every detail; they combine. The analysis always runs on all licences, as a country's
totals tie them to one another.

Writes Out/<year>/autorizzazioni-paese.tsv, one row per licence of each year asked. No report table prints a
country beside a licence: every country here is a deduction, never a fact of the report.

Three witnesses:
- the totals by country (B7; B6 for cooperation programmes): number of licences, their
  sum, their categories. A group of licences that is the only one to make them is taken;
- the payments by company (MEF II): licence number, country, amount paid, less refunds;
- Customs (M) tells what left, not where: added beside, with the degree of `collega`, and
  the quantities of its rows beside those authorised. Quantities weigh on no degree.

Three checks take links away, never add one: a licence has one MEF number; a Customs row with
exports of previous years is not of its own year's licences; the exports linked to a
country's licences cannot exceed what Customs prints for that country (M2).

Totals are of one year. Payments and exports are read across years: a licence is paid and
shipped in its own year or later, so both are matched against the licences of every year in
the database together, and an amount two of them could have received links neither.

A one-off analysis: the explorer and the MCP server do not read it (maintainer, 2026-12-31).
"""
import argparse
import bisect
import collections
import csv
import itertools
import random
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "mcp_server"))

import armtrace_mcp as mcp  # noqa: E402  `grade`, as `collega` links Customs rows

from lib.layout import year_dir  # noqa: E402

UNKNOWN = "non determinato"
GRADES = ("certo", "forte", "probabile", "debole", UNKNOWN)  # strongest first; certo only with proofs
MAX_GROUP = 4     # licences of a country still searched: beyond, the groups are too many
MAX_SHOWN = 5     # possible countries listed by name
MAX_PRINTED = 20  # chosen licences printed in full
TRIALS = 100      # shifted totals that measure how often a group turns up by chance
CHANCE = ((0.01, "forte"), (0.10, "probabile"), (1.0, "debole"))
ENOUGH = 3000     # solutions: past any use, stop looking
SHARES = {}       # chance already measured, by candidates and totals
# The first licence number of each year's applications: below, the licence is as a rule an
# earlier year's; from a later year's first number on, it is never this year's. A year not
# in the file gets its number from its own exact payments (`first_number`) and is added; a
# number already there is never computed again, so a person can correct it.
NUMBERS = ROOT / "lib" / "data" / "licence-numbers.tsv"
BAND = 500      # licence numbers counted together
ENOUGH_PAID = 10  # exact payments in the fullest band, below which nothing is told
# Days a payment's licence may be dated before the first licence seen with its number or a later one.
SLACK = 3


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


def weakest(*grades):
    return max(grades, key=GRADES.index)


class Subsets:
    """The groups of at most MAX_GROUP valued licences that make a sum, to 1 cent."""

    def __init__(self, cands):
        self.c = sorted((c for c in cands if c["value"] > 0), key=lambda c: (c["value"], c["id"]))
        self.by_value = collections.defaultdict(list)
        for i, c in enumerate(self.c):
            self.by_value[c["value"]].append(i)
        self._pairs = None

    def pairs(self):
        if self._pairs is None:
            found = collections.defaultdict(list)
            for i, a in enumerate(self.c):
                for j in range(i + 1, len(self.c)):
                    found[a["value"] + self.c[j]["value"]].append((i, j))
            self._pairs = found, sorted(found)
        return self._pairs

    def find(self, total, size, limit=ENOUGH):
        """Up to `limit` groups: a caller that only asks "one, none or more" stops early."""
        return list(itertools.islice(self.groups(total, size), limit))

    def groups(self, total, size):
        c, tol = self.c, (-1, 0, 1)
        for t in tol:
            yield from ((c[i],) for i in self.by_value.get(total + t, ()))
        if size >= 2:
            for i, a in enumerate(c):
                for t in tol:
                    yield from ((a, c[j]) for j in self.by_value.get(total + t - a["value"], ()) if j > i)
        if size >= 3:
            pairs, sums = self.pairs()
            for i, a in enumerate(c):  # a licence and a pair after it
                if a["value"] * 3 > total + 1:
                    break
                for t in tol:
                    yield from ((a, c[j], c[k]) for j, k in pairs.get(total + t - a["value"], ()) if j > i)
        if size >= 4:
            small = sums[:bisect.bisect_right(sums, total // 2 + 1)]  # the smaller two
            for t in tol:  # the sums that have their complement, found without a Python loop
                for other in filter(pairs.__contains__, map((total + t).__sub__, small)):
                    yield from ((c[i], c[j], c[k], c[m]) for k, m in pairs[other]
                                for i, j in pairs[total + t - other] if j < k)


def solutions(index, total, n, items, held, limit=ENOUGH):
    """Groups that make a country: fewer than n only if licences of no value fill it, and
    n of them must bring every category the country prints."""
    found = (g for g in index.groups(total, min(n, MAX_GROUP))
             if len(g) < n or held.union(*(c["items"] for c in g)) == items)
    return list(itertools.islice(found, limit))


def chance(index, total, n, items, held, seed):
    """Share of totals near this one, drawn at random, that some group also makes."""
    rng = random.Random(seed)
    step = 100 if total % 100 == 0 else 1  # round totals stay round
    hits = sum(bool(solutions(index, int(total * rng.uniform(0.9, 1.1)) // step * step, n, items, held, 1))
               for _ in range(TRIALS))
    return hits / TRIALS


def solve(countries, licences, fixed, seed="", can=None):
    """(found {licence id: country, grade, why}, open {country: licences and value left}).
    `fixed` {licence id: (country, grade)} is taken as known. A country is solved only
    where one group makes its totals; what one country takes, the others lose, until
    nothing changes. `can` {licence id: countries not proven impossible} narrows the candidates."""
    can = can or {}
    known = {k: {"country": c, "grade": g, "why": ""} for k, (c, g) in fixed.items()}
    found, searched = {}, set()
    changed = True
    while changed:
        changed = False
        for name, country in sorted(countries.items(), key=lambda kv: (kv[1]["n"], kv[0])):
            mine = [c for c in licences if known.get(c["id"], {}).get("country") == name]
            total = country["value"] - sum(c["value"] for c in mine)
            left = country["n"] - len(mine)
            if not 0 < left <= MAX_GROUP or total <= 1 or name in searched:
                continue
            fits = [c for c in licences if c["items"] <= country["items"] and c["value"] <= total + 1
                    and name in can.get(c["id"], (name,))]
            index = Subsets([c for c in fits if c["id"] not in known])
            held = frozenset().union(*(c["items"] for c in mine))
            got = solutions(index, total, left, country["items"], held, 2)
            if len(got) != 1:
                continue
            searched.add(name)
            asked = (tuple(c["id"] for c in index.c), total, left, frozenset(country["items"]), held)
            if asked not in SHARES:
                SHARES[asked] = chance(index, total, left, country["items"], held, f"{seed}/{name}")
            share = SHARES[asked]
            grade = next(g for limit, g in CHANCE if share <= limit)
            # Were it not for licences given to other countries, would the group still be alone?
            others = [c for c in fits if known.get(c["id"], {}).get("country") != name]
            used = [known[c["id"]]["grade"] for g in solutions(Subsets(others), total, left,
                                                                country["items"], held)
                    for c in g if c["id"] in known]
            grade = weakest(grade, *used, *(known[c["id"]]["grade"] for c in mine))
            why = (f"unico gruppo di {len(got[0])} licenze che dà il totale di {name} "
                   f"(coincidenza casuale {share:.0%})")
            for c in got[0]:
                found[c["id"]] = known[c["id"]] = {"country": name, "grade": grade, "why": why}
                changed = True
    remaining = {}
    for name, country in countries.items():
        mine = [c for c in licences if known.get(c["id"], {}).get("country") == name]
        remaining[name] = {"n": country["n"] - len(mine), "items": country["items"],
                           "value": country["value"] - sum(c["value"] for c in mine)}
    return found, remaining


def could(c, number, paid_in):
    """A payment of year `paid_in`, under this licence number, can be of this licence."""
    later = min((n for y, n in NEW_NUMBER.items() if y > c["year"]), default=float("inf"))
    return c["year"] <= paid_in and number < later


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


def payment_links(payments, licences, countries, can=None):
    """(links {licence id: [link]}, refused payments).
    `countries` {year: {name: [its totals]}}. A payment equal to one licence of the company,
    and one only, links it, be it one year's amount or the sum of several; a part payment only
    where one licence alone can have received it."""
    can = can or {}

    def allows(c, name):
        return name in can.get(c["id"], (name,))

    def fits(c, name):
        return any(c["items"] <= x["items"] for x in countries[c["year"]].get(name, ()))

    by_firm = collections.defaultdict(list)
    for c in licences:
        by_firm[c["firm"]].append(c)
    keys = collections.defaultdict(list)  # one licence number: its payments, a year each
    for p in sorted(payments, key=lambda p: p["year"]):
        keys[p["firm"], p["number"], p["country"]].append(p)
    amounts = {}  # what was paid under a number: each year's, and all of them together
    for key, all_paid in keys.items():
        paid = net_of_refunds(all_paid)
        amounts[key] = list(paid)
        if len(paid) > 1:
            amounts[key].append({**paid[-1], "paid": sum(p["paid"] for p in paid),
                                 "years": tuple(p["year"] for p in paid),
                                 "refunded": any(p.get("refunded") for p in paid)})
    exact = {key: {c["id"]: (c, p) for p in many if p["paid"] > 0 for c in by_firm[key[0]]
                   if c["value"] == p["paid"] and could(c, key[1], p["year"]) and allows(c, key[2])}
             for key, many in amounts.items()}
    claims = collections.defaultdict(list)  # licence: the numbers that paid its whole value
    for (_, number, _), found in exact.items():
        if len(found) == 1:
            (c, _), = found.values()
            claims[c["id"]].append((number, NEW_NUMBER.get(c["year"], 0) <= number))

    def chosen(ident):
        """A licence has one number: of several, the one of its own year, if one only is."""
        numbers = {n for n, _ in claims[ident]}
        return numbers if len(numbers) == 1 else {n for n, new in claims[ident] if new}

    links, refused, dated = collections.defaultdict(list), [], []

    def link(c, p, grade, why):
        if p.get("refunded"):
            why += " (al netto dei rimborsi)"
        links[c["id"]].append({"country": p["country"], "grade": grade, "number": p["number"],
                               "paid": p["paid"], "why": why, "years": p.get("years", (p["year"],)),
                               "file": p.get("file"), "page": p.get("page")})

    def when(p):
        return " e ".join(map(str, p.get("years", (p["year"],))))

    for found in exact.values():
        if len(found) != 1:
            continue
        (c, p), = found.values()
        if chosen(c["id"]) != {p["number"]}:
            continue
        if not fits(c, p["country"]):
            refused.append((p, c))
            continue
        new = p["number"] >= NEW_NUMBER[c["year"]]
        grade = "forte" if new and len(claims[c["id"]]) == 1 else "probabile"
        link(c, p, grade, f"MEF II {when(p)} n. {p['number']}: pagato l'intero importo, {p['country']}"
             + ("" if new else " (numero di un anno precedente)"))
        if grade == "forte":
            dated.append((p["number"], c["date"]))
    whole = set(claims)  # paid in full, under one number or several: no part payment is theirs

    def first_date(number):
        later = [date for n, date in dated if n >= number]
        return min(later) if later else None

    parts = collections.defaultdict(list)  # licence: the part payments only it could have had
    for key, many in amounts.items():
        p = many[-1] if many else None  # all that was paid under the number
        if not p or exact[key]:
            continue
        since = first_date(p["number"])
        cands = [c for c in by_firm[p["firm"]]
                 if c["id"] not in whole and c["value"] >= p["paid"] and fits(c, p["country"]) and allows(c, p["country"])
                 and could(c, p["number"], p["year"]) and p["number"] >= NEW_NUMBER[c["year"]]
                 and (since is None or days(c["date"]) >= days(since) - SLACK)]
        if len(cands) == 1:
            parts[cands[0]["id"]].append((cands[0], p))
    for claimed in parts.values():
        if len(claimed) == 1:  # a licence has one number: two that claim it say nothing
            (c, p), = claimed
            # right 7 times in 11 on exact payments cut in half (2025): a hint, no more
            link(c, p, "debole", f"MEF II {when(p)} n. {p['number']}: pagamento parziale, "
                 f"{p['country']}; unica licenza dell'impresa compatibile")
    return dict(links), refused


def days(date):
    y, m, d = map(int, date.split("-"))
    return y * 372 + m * 31 + d  # ordinal enough for a few days' slack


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


def customs(db, licences):
    """{licence id: (degree, exported, file, page, years, quantities, other, {year: exported})}:
    M rows whose best matches are all one licence's items, among the licences of the row's year
    and of the years before. A row with exports of previous years is never of its own year's
    licences. `quantities` and `other` as `compare` gives them."""
    by_firm = collections.defaultdict(list)
    for a in licences:
        head = {row: (value, currency)
                for row, (_, _, value, currency) in enumerate(a["items_rows"], a["id"][1])
                if value is not None}
        for riga, material, _, _ in a["items_rows"]:
            by_firm[a["firm"]].append((a["id"], material, head.get(riga)))
    got = collections.defaultdict(list)
    lines = query(db, "SELECT * FROM dog_a1c2_m ORDER BY year, row_ord")
    for r in lines:
        amount = (r["ammontare_in_valuta"], r["codice_valuta"])
        graded = [(mcp.grade(amount[0] is not None and amount == value,
                             r["materiale_oggetto_del_contratto"], material), ident)
                  for ident, material, value in by_firm[r["id_ditta"]]
                  if ident[0] < r["year"] or (ident[0] == r["year"] and not r["utilizzo_anni_precedenti_euro"])]
        best = min((g for g, _ in graded if g), key=mcp.GRADES.index, default=None)
        same = {ident for g, ident in graded if g == best}
        if best and len(same) == 1:
            got[same.pop()].append((best, cents(r["stato_avanzamento_annuale_euro"]),
                                    r["source_file"], r["pdf_page"], r["year"], r))
    goods = {a["id"]: a["goods"] for a in licences}
    out = {}
    for ident, rows in got.items():
        # forte and probabile rows are one contract's lines; debole only if there is nothing else
        mine = [r for r in rows if r[0] != "debole"] or rows
        worst = max((r[0] for r in mine), key=mcp.GRADES.index)
        by_year = collections.Counter()
        for r in mine:
            by_year[r[4]] += r[1]
        out[ident] = (worst, sum(r[1] for r in mine), mine[0][2], mine[0][3],
                      sorted({r[4] for r in mine}), *compare(goods[ident], [r[5] for r in mine], lines),
                      dict(by_year))
    return out


def compare(goods, mine, lines):
    """([(material, authorised, exported)], other). Quantities are compared material by
    material, for the licence's goods whose description a linked M row has, whole or cut
    short. `other`: the quantity on the same contracts' M rows counted in none of them, so
    that an equality is not read as the whole contract."""
    authorised, name = collections.Counter(), {}
    for material, qty in goods:
        name.setdefault(mcp.words(material), material)
        authorised[mcp.words(material)] += qty or 0
    exported, counted = collections.Counter(), set()
    for r in mine:
        same = [key for key, material in name.items()
                if mcp.grade(True, r["materiale_oggetto_del_contratto"], material) in ("forte", "probabile")]
        if len(same) == 1:
            exported[same[0]] += r["quantita"] or 0
            counted.add((r["year"], r["row_ord"]))

    def contract(r):
        return r["year"], r["id_ditta"], r["codice_valuta"], r["ammontare_in_valuta"]

    contracts = {contract(r) for r in mine if r["ammontare_in_valuta"] is not None}
    other = sum(r["quantita"] or 0 for r in lines
                if contract(r) in contracts and (r["year"], r["row_ord"]) not in counted)
    return [(name[k], authorised[k], q) for k, q in exported.items()], other


def over(rows, countries):
    """Countries given more licences, or more money, than they print."""
    out = []
    for name, total in countries.items():
        mine = [r for r in rows if r["paese"] == name]
        if len(mine) > total["n"] or sum(r["cents"] for r in mine) > total["value"] + 5:
            out.append(name)
    return out


def hold_to_the_totals(rows, b7, b6):
    """A country cannot receive more than it prints: there the links other than forte are
    withdrawn, and if that is not enough, all of them. Returns what was withdrawn."""
    withdrawn = []
    for countries, pool in ((b7, [r for r in rows if not r["programma"]]),
                            (b6, [r for r in rows if r["programma"]])):
        for keep in (("certo", "forte"), ("certo",)):
            for name in over(pool, countries):
                for r in pool:
                    if r["paese"] == name and r["grado"] not in keep:
                        withdrawn.append((name, r["operatore"], r["data"], r["euro"], r["grado"]))
                        r.update(paese="", grado=UNKNOWN, paesi_possibili="", url_b="",
                                 prova=f"ritirato: {name} avrebbe più di quanto la tabella stampa; " + r["prova"])
    return withdrawn


def customs_totals(db, spelt):
    """{year: {country: what Customs says left for it}} (M2, which adds up to M)."""
    out = collections.defaultdict(collections.Counter)
    for r in query(db, "SELECT year, id_nazione, stato_avanzamento_annuale_euro AS euro FROM dog_a1c2_m2"):
        out[r["year"]]  # a year with the table: a country it does not print received nothing
        if r["id_nazione"] in spelt:
            out[r["year"]][spelt[r["id_nazione"]]] += cents(r["euro"])
    return out


def hold_to_customs(rows, sent):
    """Exports linked to a country's licences cannot exceed what M2 prints for it that year:
    there the Customs links other than forte are withdrawn, and if that is not enough, all of
    them. The country stays. Returns what was withdrawn."""
    withdrawn = []
    for year, totals_ in sorted(sent.items()):
        for keep in (("forte",), ()):
            there = collections.defaultdict(list)
            for r in rows:
                if r["paese"] and year in r["by_year"]:
                    there[r["paese"]].append(r)
            for name, mine in sorted(there.items()):
                if sum(r["by_year"][year] for r in mine) <= totals_.get(name, 0) + 5:
                    continue
                for r in mine:
                    if r["grado_dogane"] not in keep:
                        withdrawn.append((name, year, r["operatore"], r["data"], r["euro"], r["grado_dogane"]))
                        r.update(esportato="", grado_dogane="", anni_dogane="", quantita="",
                                 quantita_non_attribuita="", url_dogane="", by_year={},
                                 prova=f"Dogane ritirate: {name} avrebbe nel {year} più esportazioni "
                                       f"di quante M2 stampa; {r['prova']}")
    return withdrawn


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


def build(path, *years, proofs=None):
    """One row per licence of the years asked, in A1's order. Every year of the database
    takes part: payments and exports are matched across them.
    `proofs` (what tools/licence_proofs.py proved): ({licence id: (country, why)},
    {licence id: countries not ruled out}). A country ruled out is no candidate anywhere."""
    proven, can = proofs or ({}, {})
    db = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    have = sorted((y for (y,) in db.execute("SELECT DISTINCT year FROM mae_a1")), reverse=True)
    if missing := set(years) - set(have):
        raise SystemExit(f"anni non disponibili: {sorted(missing)}; ci sono {sorted(have)}")
    spelt = {}  # {id_nazione: name}: the witnesses are matched by nation, not by spelling
    data = {year: of_year(db, year, spelt) for year in have}  # the latest year names a nation
    licences = [a for year in have for a in data[year][0]]
    both = {year: {name: [c for c in (b7.get(name), b6.get(name)) if c] for name in {*b7, *b6}}
            for year, (_, b7, b6) in data.items()}
    pays = [p for year in have for p in payments(db, year, spelt)]
    if added := add_numbers(data, pays, NEW_NUMBER):
        write_numbers(NEW_NUMBER)
        for year, number in added.items():
            print(f"{year}: primo numero di autorizzazione calcolato, {number} "
                  f"(salvato in {NUMBERS.relative_to(ROOT)})")
    links, refused = payment_links(pays, licences, both, can)
    exported = customs(db, licences)
    asked = {mcp.plain(r["name"]): spelt[r["id"]]
             for r in query(db, "SELECT name, id FROM country_name") if r["id"] in spelt}
    url = {(r["year"], r["file"]): r["url"] for r in query(db, "SELECT year, file, url FROM fonte")}
    sent = customs_totals(db, spelt)
    db.close()
    out, report_ = [], {"alone": {}, "links": {}, "refused": [], "licences": [], "withdrawn": [],
                        "payments": pays, "unlisted": [], "spellings": asked}
    every = []  # M2 is held against the licences of all years: an export is of any of them
    for year in sorted(have):
        mine = report_ if year in years else {k: type(v)() for k, v in report_.items()}
        every += rows_of(year, data[year], links, exported, url, pays, mine, proven, can)
        if year in years:
            report_["licences"] += data[year][0]
            report_["links"].update((a["id"], links[a["id"]]) for a in data[year][0] if a["id"] in links)
            report_["refused"] += [(p, c) for p, c in refused if c["year"] == year]
    report_["customs"] = hold_to_customs(every, sent)
    for r in every:
        del r["by_year"]
    out = [r for r in every if r["anno"] in years]
    build.report = report_
    return out


def rows_of(year, data, links, exported, url, pays, report_, proven, can):
    licences, b7, b6 = data
    plain = [a for a in licences if not a["programme"]]
    coop = [a for a in licences if a["programme"]]

    def link(year, file, page):
        return f"{url[year, file]}#page={page}"

    by_total, remaining = {}, {}
    for table, countries, pool in (("B7", b7, plain), ("B6", b6, coop)):
        # Forte payments first, then the totals; the totals alone are the independent witness.
        fixed = {}
        for a in pool:
            sure = {x["country"] for x in links.get(a["id"], ()) if x["grade"] == "forte"}
            if len(sure) == 1 and sure <= set(countries):
                fixed[a["id"]] = (sure.pop(), "forte")
        only = {a["id"]: {"country": proven[a["id"]][0], "grade": "certo", "why": proven[a["id"]][1]}
                for a in pool if a["id"] in proven}
        if table == "B6":
            for a in pool:  # one country alone has this programme and category
                alone = [n for n, c in countries.items() if a["items"] <= c["items"]]
                if len(alone) == 1 and a["id"] not in only:
                    only[a["id"]] = {"country": alone[0], "grade": "forte",
                                     "why": f"solo {alone[0]} ha questo programma e categoria in B6"}
        first, _ = solve(countries, pool, {k: (v["country"], v["grade"]) for k, v in only.items()},
                         f"{year}/{table}", can)
        then, left = solve(countries, pool,
                           {**fixed, **{k: (v["country"], v["grade"]) for k, v in only.items()}},
                           f"{year}/{table}", can)
        report_["alone"].update({**first, **only})
        by_total.update({**then, **first, **only})
        remaining[table] = left

    out = []
    for a in licences:
        table = "B6" if a["programme"] else "B7"
        total, paid = by_total.get(a["id"]), links.get(a["id"], [])
        said = {x["country"] for x in paid} | ({total["country"]} if total else set())
        country, grade, why, possible = "", UNKNOWN, "", ""
        if len(said) == 1:
            country = said.pop()
            grades = [x["grade"] for x in paid] + ([total["grade"]] if total else [])
            grade = min(grades, key=GRADES.index)
            if total and paid and grade != "certo":
                grade = "forte"  # two witnesses that share nothing
            why = "; ".join([*([total["why"]] if total else []), *(x["why"] for x in paid)])
        else:
            if said:
                why = "prove in contraddizione: " + "; ".join(
                    [*([total["why"]] if total else []), *(x["why"] for x in paid)])
            open_ = [n for n, c in sorted(remaining[table].items()) if c["n"] > 0
                     and a["items"] <= c["items"] and a["value"] <= c["value"] + 1
                     and n in can.get(a["id"], (n,))]
            possible = ", ".join(open_) if len(open_) <= MAX_SHOWN else f"{len(open_)} paesi"
            if len(open_) > MAX_SHOWN:
                report_["unlisted"].append(open_)
        where = (b6 if a["programme"] else b7).get(country)
        dog = exported.get(a["id"])
        pay = paid[0] if paid else None
        out.append({
            "cents": a["value"], "anno": year,
            "operatore": a["name"], "id_ditta": a["firm"], "data": a["date"],
            "euro": money(a["value"]),
            "val_fini_dog": money(a["customs_value"]) if a["customs_value"] else "",
            "categorie": " ".join(sorted(a["cats"])),
            "materiali": " | ".join(dict.fromkeys(m for m, _ in a["materials"] if m)),
            "programma": a["programme"] or "",
            "paese": country, "grado": grade, "prova": why, "paesi_possibili": possible,
            "numero_mef": " ".join(str(x["number"]) for x in paid),
            "anni_mef": " ".join(map(str, sorted({y for x in paid for y in x["years"]}))),
            "pagato": money(sum(x["paid"] for x in paid)) if paid else "",
            "esportato": money(dog[1]) if dog else "", "grado_dogane": dog[0] if dog else "",
            "anni_dogane": " ".join(map(str, dog[4])) if dog else "",
            "quantita": " | ".join(f"{m}: autorizzati {a:g}, esportati {e:g}" for m, a, e in dog[5])
            if dog else "",
            "quantita_non_attribuita": f"{dog[6]:g}" if dog and dog[6] else "",
            "url_a1": link(year, a["file"], a["page"]),
            "url_b": link(year, where["file"], where["page"]) if where else "",
            "url_mef": link(pay["years"][-1], pay["file"], pay["page"]) if pay else "",
            "url_dogane": link(dog[4][0], dog[2], dog[3]) if dog else "",
            "by_year": dog[7] if dog else {}})
    report_["withdrawn"] += hold_to_the_totals(out, b7, b6)
    for r in out:
        del r["cents"]
    return out


def report(rows):
    """What a person checks: how many per degree, and where the witnesses disagree."""
    r = build.report
    for g in GRADES:
        mine = [x for x in rows if x["grado"] == g]
        if g == "certo" and not mine:
            continue
        print(f"{g}: {len(mine)} licenze, {money(sum(cents(float(x['euro'])) for x in mine))} euro")
    both = [(r["alone"][k]["country"], {x["country"] for x in r["links"][k]})
            for k in r["alone"] if k in r["links"]]
    print(f"controllo indipendente (totali da soli contro MEF): concordi "
          f"{sum(paid == {total} for total, paid in both)} su {len(both)}")
    for p, c in r["refused"]:
        print(f"scartato: {c['name']} {c['date']} {money(c['value'])}: MEF n. {p['number']} dice "
              f"{p['country']}, che non ha le categorie {' '.join(sorted(c['cats']))}")
    for name, firm, date, euro, grade in r["withdrawn"]:
        print(f"ritirato (supera i totali di {name}): {firm} {date} {euro}, era {grade}")
    for name, year, firm, date, euro, grade in r["customs"]:
        print(f"Dogane ritirate (oltre M2 {year} di {name}): {firm} {date} {euro}, era {grade}")
    for x in rows:
        if x["prova"].startswith("prove in contraddizione"):
            print(f"contraddizione: {x['operatore']} {x['data']} {x['euro']}: {x['prova']}")


def name_of(paese):
    """The name the rows use for a country asked by any spelling the reports print."""
    spellings = getattr(build, "report", {}).get("spellings", {})
    return mcp.plain(spellings.get(mcp.plain(paese), paese))


def select(rows, paese=None, numero=None, materiale=None, azienda=None):
    """The rows that meet every filter given. A country is met by any of its whole names,
    linked or among the possible ones; material and company by a part of their text."""
    out = []
    for r in rows:
        if paese and name_of(paese) not in map(mcp.plain, [r["paese"], *r["paesi_possibili"].split(", ")]):
            continue
        if numero and str(numero) not in r["numero_mef"].split():
            continue
        if materiale and mcp.plain(materiale) not in mcp.plain(r["materiali"]):
            continue
        if azienda and mcp.plain(azienda) not in mcp.plain(r["operatore"]):
            continue
        out.append(r)
    return out


def unlisted(paese):
    """Licences not determined that could be of this country but do not name it."""
    return sum(name_of(paese) in map(mcp.plain, can) for can in build.report["unlisted"])


def show(rows, chosen, args):
    """The chosen licences, the surest first, with everything known about each."""
    print(f"\n{len(chosen)} licenze scelte: " + ", ".join(
        f"{g} {sum(r['grado'] == g for r in chosen)}" for g in GRADES))
    if args.paese and (hidden := unlisted(args.paese)):
        print(f"(altre {hidden} licenze non determinate possono essere di questo paese: hanno più di "
              f"{MAX_SHOWN} paesi possibili, non elencati qui)")
    ordered = sorted(chosen, key=lambda r: GRADES.index(r["grado"]))
    for r in ordered if args.tutte else ordered[:MAX_PRINTED]:
        print(f"\n--- {r['operatore']} · {r['data']} · {r['grado']} {r['paese']}")
        for key, value in r.items():
            if value and key not in ("operatore", "data", "grado", "paese"):
                print(f"{key}: {value}")
    if len(ordered) > MAX_PRINTED and not args.tutte:
        print(f"\n... stampate {MAX_PRINTED} di {len(ordered)}: --tutte per le altre")
    if args.numero and not chosen:  # the number may be paid and linked to no licence
        paid = [p for p in build.report["payments"] if p["number"] == args.numero]
        print(f"nessuna licenza legata al n. {args.numero}" + ("" if paid else ", che MEF II non ha"))
        for p in paid:
            names = sorted({r["operatore"] for r in rows if r["id_ditta"] == p["firm"]})
            print(f"MEF II: {', '.join(names) or p['firm']}, {p['country']}, pagato {money(p['paid'])} "
                  f"({p['year']}, pagina {p['page']})")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("year", type=int, nargs="+")
    ap.add_argument("--paese")
    ap.add_argument("--numero", type=int, help="numero di autorizzazione (MEF)")
    ap.add_argument("--materiale")
    ap.add_argument("--azienda")
    ap.add_argument("--tutte", action="store_true", help="stampa tutte le licenze scelte")
    args = ap.parse_args()
    rows = build(ROOT / "site" / "armtrace.sqlite", *args.year)
    for year in sorted(set(args.year)):
        path = year_dir(year, ROOT) / "autorizzazioni-paese.tsv"
        with open(path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, rows[0], delimiter="\t", lineterminator="\n")
            w.writeheader()
            w.writerows(r for r in rows if r["anno"] == year)
        print(path)
    asked = {k: getattr(args, k) for k in ("paese", "numero", "materiale", "azienda")}
    if any(asked.values()):
        show(rows, select(rows, **asked), args)
    else:
        report(rows)


if __name__ == "__main__":
    main()
