"""What the country totals (B7, B6), MEF's end users and Customs' country totals (M2) prove about
licences: true in every assignment that gives each country its number of licences, their sum and
its categories, each paid licence its payment's end user, and no country more exports in a year
than M2 prints for it (plan-risolutore.md).

Every MEF number is one licence and only one (maintainer, 2027-01-01): of the same company, of the
year whose numbers it is among, worth at least what was paid under it (instalments), going to its
end user. Numbers before the first imported year ask for no licence here. --senza-numeri leaves
this out. A number no licence can be is listed, and asks for nothing.

A licence's destination is its MEF end user (maintainer, 2027-01-01). Which payment is whose is
not printed: only the `forte` links of `licence_countries.payment_links` are taken (the whole
amount, one licence that could have it, a number of its own year). --senza-mef leaves them out.

So with Customs: only `forte` links of `licence_countries.customs` (no row with exports of earlier
years is of its own year's licences), and Customs' destination taken as the licence's.
--senza-dogane leaves them out. The tool's other rules on payments (one MEF number a licence,
refunds, none before its licence) decide which MEF links are `forte`.

Two methods, both only ever taking a country away:
- `narrow`: a licence stays a candidate of a country only while the country's number of
  licences can still make its sum with it; then the numbers of all countries together. Exact
  and fast, on B7 and B6;
- `prove`: CP-SAT, one licence at a time: no solution without that country. Only B6 is small
  enough: on B7 (2000 licences, 90 countries) no solution at all is found (measured 2024-2025).
A time limit reached proves nothing.

    python3 tools/licence_proofs.py 2024 2025             # needs site/armtrace.sqlite
    python3 tools/licence_proofs.py 2024 2025 --confronto # against licence_countries.py, and feeding it

A path of its own, beside tools/licence_countries.py, which does not use it: writes
Out/<year>/autorizzazioni-certe.tsv, one row per licence, `certo` or `non determinato`.
--senza-risolutore leaves CP-SAT out (seconds instead of many minutes, no ortools).
"""
import argparse
import collections
import csv
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import eval_licences as ev  # noqa: E402
import licence_countries as lc  # noqa: E402

TOLERANCE = 5        # cents, as `licence_countries.over`
SOLVER_TOLERANCE = 100  # looser than TOLERANCE: what cannot be done with it cannot without
# CP-SAT's own measure of work, not seconds: the same input gives the same answer anywhere.
SEARCH = 300.0       # to find one solution
PROOF = 1.0          # to prove one licence


def domains(countries, licences):
    """({licence id: countries it can be of}, ids whose categories no country has all of).
    Those are held to one of the categories only: B6 prints none for a category a licence of no
    value brings (2024: two licences)."""
    out, loose = {}, set()
    for a in licences:
        small = {n: c for n, c in countries.items() if a["value"] <= c["value"] + TOLERANCE}
        out[a["id"]] = {n for n, c in small.items() if a["items"] <= c["items"]}
        if not out[a["id"]]:
            out[a["id"]] = {n for n, c in small.items() if a["items"] & c["items"]}
            loose.add(a["id"])
    return out, loose


def narrow(countries, licences, can, caps=None, exports=None):
    """Takes out of `can` the countries whose number and sum of licences rule a licence out,
    until nothing changes. False where the totals cannot be met at all.
    `caps` {(year, country): what Customs says left for it}, `exports` {year: {licence id: cents}}."""
    value = {a["id"]: a["value"] for a in licences}
    ordered = sorted(value, key=lambda k: (value[k], k))
    changed = True
    while changed:
        changed = False
        for name, total in sorted(countries.items()):
            mine = [k for k in ordered if name in can[k]]
            for year, sent in sorted((exports or {}).items()):
                if (year, name) not in (caps or {}):
                    continue
                room = caps[year, name] + TOLERANCE - sum(sent.get(k, 0) for k in mine if len(can[k]) == 1)
                if room < 0:
                    return False
                for k in mine:
                    if len(can[k]) > 1 and name in can[k] and sent.get(k, 0) > room:
                        can[k] = can[k] - {name}
                        changed = True
            if changed:
                break
            sure = [k for k in mine if len(can[k]) == 1]
            free = [value[k] for k in mine if len(can[k]) > 1]
            need = total["n"] - len(sure)
            left = total["value"] - sum(value[k] for k in sure)
            if not 0 <= need <= len(free):
                return False
            low, high = sum(free[:need]), sum(free[len(free) - need:])
            if low > left + TOLERANCE or high < left - TOLERANCE:
                return False
            at = 0
            for k in mine:
                if len(can[k]) == 1:
                    continue
                v, i = value[k], at
                at += 1
                # the least and the most `need` free licences make with this one among them
                least = low if i < need else low - free[need - 1] + v if need else 0
                most = high if i >= len(free) - need else high - free[len(free) - need] + v if need else 0
                if not need or least > left + TOLERANCE or most < left - TOLERANCE:
                    can[k] = can[k] - {name}
                    changed = True
            if changed:
                break  # the sorted lists above are stale
        if not all(can.values()):
            return False
    return True


def by_numbers(countries, can):
    """{licence id: country} where every assignment giving each country its number of licences
    puts the licence there; None where no assignment does."""
    at, load = {}, collections.defaultdict(list)

    def place(k, seen):
        for c in sorted(can[k]):
            if c in seen:
                continue
            seen.add(c)
            if len(load[c]) < countries[c]["n"]:
                load[c].append(k)
                at[k] = c
                return True
            for other in list(load[c]):
                if place(other, seen):
                    load[c].remove(other)
                    load[c].append(k)
                    at[k] = c
                    return True
        return False

    if not all(place(k, set()) for k in sorted(can)) or len(can) != sum(c["n"] for c in countries.values()):
        return None
    # A licence moves from A to B only if others can move, in a ring, from B back to A.
    moves = collections.defaultdict(set)
    for k, c in at.items():
        moves[c] |= can[k] - {c}
    reach = {}
    for start in countries:
        seen, todo = {start}, [start]
        while todo:
            for c in moves[todo.pop()] - seen:
                seen.add(c)
                todo.append(c)
        reach[start] = seen
    return {k: c for k, c in at.items() if not any(d != c and c in reach[d] for d in can[k])}


def prove(countries, licences, can, caps=None, exports=None, numbers=None, search=SEARCH, proof=PROOF):
    """(found a solution, {licence id: country} that CP-SAT proves, licences left open by the
    time limit). Only licences with more than one country left are asked."""
    from ortools.sat.python import cp_model

    model = cp_model.CpModel()
    x = {(a["id"], c): model.NewBoolVar("") for a in licences for c in sorted(can[a["id"]])}
    for a in licences:
        model.AddExactlyOne(x[a["id"], c] for c in sorted(can[a["id"]]))
    for name, total in sorted(countries.items()):
        mine = [a for a in licences if name in can[a["id"]]]
        model.Add(sum(x[a["id"], name] for a in mine) == total["n"])
        model.AddLinearConstraint(sum(a["value"] * x[a["id"], name] for a in mine),
                                  total["value"] - SOLVER_TOLERANCE, total["value"] + SOLVER_TOLERANCE)
        for item in sorted(total["items"]):
            model.AddBoolOr([x[a["id"], name] for a in mine if item in a["items"]])

    for (year, name), cap in sorted((caps or {}).items()):
        sent = exports.get(year, {})
        model.Add(sum(sent[a["id"]] * x[a["id"], name] for a in licences
                      if a["id"] in sent and name in can[a["id"]]) <= cap + TOLERANCE)

    # a number is one of its licences, which then goes to its country; here only where all of
    # its candidates are among these licences
    of_licence = collections.defaultdict(list)
    for key, (country, cands) in sorted((numbers or {}).items()):
        if not all(k in can for k in cands):
            continue
        chosen = []
        for k in cands:
            if country in can[k]:
                y = model.NewBoolVar("")
                model.AddImplication(y, x[k, country])
                of_licence[k].append(y)
                chosen.append(y)
        if chosen:
            model.AddExactlyOne(chosen)
    for some in of_licence.values():
        model.AddAtMostOne(some)

    def solve(without, limit):
        asked = model.Clone()
        if without is not None:
            asked.AddBoolOr([asked.GetBoolVarFromProtoIndex(without.Index()).Not()])
        solver = cp_model.CpSolver()
        solver.parameters.num_workers = 1
        solver.parameters.linearization_level = 2
        solver.parameters.max_deterministic_time = limit
        status = solver.Solve(asked)
        found = status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
        return status == cp_model.INFEASIBLE, {k for k, v in x.items() if solver.Value(v)} if found else None

    _, first = solve(None, search)
    if first is None:
        return False, {}, 0
    # A country every solution seen so far gives the licence: the only one worth asking about.
    same = {k for k in first if len(can[k[0]]) > 1}
    proved, open_ = {}, 0
    for key in sorted(same):
        if key not in same:
            continue
        impossible, other = solve(x[key], proof)
        if impossible:
            proved[key[0]] = key[1]
        elif other:
            same &= other
        else:
            open_ += 1
    return True, proved, open_


def with_links(countries, can, given):
    """`can` with each licence of `given` {id: country} held to it, and the ids refused: its
    country lacks its categories, or the totals cannot be met with it."""
    def met(trial):
        return narrow(countries, [{"id": k, "value": value[k]} for k in trial], trial) \
            and by_numbers(countries, trial) is not None

    value = given["values"]
    links = {k: c for k, c in sorted(given["links"].items()) if k in can}
    refused = [k for k, c in links.items() if c not in can[k]]
    blocks = collections.defaultdict(dict)  # a country's links: kept or refused together
    for k, c in links.items():
        if k not in refused:
            blocks[c][k] = {c}
    held = {}
    for country, block in sorted(blocks.items()):
        # which of a country's links is wrong the totals do not say: none is used
        if met({**can, **block}):
            held.update(block)
        else:
            refused += block
    if not met({**can, **held}):  # countries that only clash together: no link at all
        refused, held = list(links), {}
    trial = {**can, **held}
    return (trial, refused) if met(trial) else (can, refused)


def with_caps(countries, licences, can, caps, exports):
    """(`caps` that the totals can be met with, refused (year, country) and licence ids).
    A licence no country has room for is linked to exports that are not its own."""
    mine = {a["id"] for a in licences}
    exports = {y: {k: v for k, v in sent.items() if k in mine} for y, sent in exports.items()}
    lost = {k for k in mine if not any(
        all(sent.get(k, 0) <= caps.get((y, c), float("inf")) + TOLERANCE for y, sent in exports.items())
        for c in can[k])}
    exports = {y: {k: v for k, v in sent.items() if k not in lost} for y, sent in exports.items()}

    def met(some):
        trial = dict(can)
        return narrow(countries, licences, trial, some, exports) and by_numbers(countries, trial) is not None

    caps = {(y, c): v for (y, c), v in caps.items() if c in countries and y in exports}
    held = dict(caps) if met(caps) else {key: v for key, v in caps.items() if met({key: v})}
    if not met(held):
        held = {}
    return held, exports, sorted(set(caps) - set(held)), sorted(lost)


def place_numbers(numbers, can):
    """({licence id: number} that only it can be, numbers no licence can be).
    `numbers` {(firm, number): (country, candidate licence ids)}; `can` {licence id: countries}.
    A licence taken by a number is no other's; numbers that together have too few licences are
    all refused, since which of them is wrong is not told."""
    taken, refused = {}, set()
    changed = True
    while changed:
        changed = False
        for key, (country, cands) in sorted(numbers.items()):
            if key in refused or key in taken.values():
                continue
            free = [k for k in cands if k not in taken and country in can[k]]
            if len(free) == 1:
                taken[free[0]] = key
                changed = True
            elif not free:
                refused.add(key)
    holder = {}  # a maximum matching of the other numbers to the other licences

    def place(key, seen):
        country, cands = numbers[key]
        for k in cands:
            if k in seen or k in taken or country not in can[k]:
                continue
            seen.add(k)
            if k not in holder or place(holder[k], seen):
                holder[k] = key
                return True
        return False

    for key in sorted(numbers):
        seen = set()
        if key not in refused and key not in taken.values() and not place(key, seen):
            refused |= {key, *(holder[k] for k in seen)}
    return taken, refused


def certain(countries, licences, table, solver=False, links=None, caps=None, exports=None, numbers=None,
            reasons=None):
    """({licence id: (country, why)}, {licence id: countries not ruled out}, notes for a person)
    for the licences of one year's B7, or of its B6."""
    can, loose = domains(countries, licences)
    if not licences:
        return {}, {}, []
    links, caps, exports = links or {}, caps or {}, exports or {}
    # what the totals prove by themselves, to say which proofs lean on MEF
    alone, _, _ = certain(countries, licences, table) if links or caps else ({}, {}, [])
    refused = []
    if links:
        can, refused = with_links(countries, can, {"links": links, "values": {a["id"]: a["value"] for a in licences}})
    notes = [f"{table} {k}: il paese MEF {links[k]} non sta con i totali: collegamento non usato" for k in refused]
    if caps:
        caps, exports, over, lost = with_caps(countries, licences, can, caps, exports)
        notes += [f"{table}: i totali non stanno con M2 {y} di {c}: il tetto non è usato" for y, c in over]
        notes += [f"{table} {k}: esportazioni Dogane oltre M2 di ogni paese possibile: collegamento non usato"
                  for k in lost]
    if not narrow(countries, licences, can, caps, exports) or (counted := by_numbers(countries, can)) is None:
        return {}, {}, [f"{table}: i totali non si possono soddisfare tutti insieme: nessuna certezza"]
    out = {}

    def said(k, country, how):
        leans = (links or caps) and (k not in alone or alone[k][0] != country)
        given = f"i totali {table}, gli utilizzatori finali MEF e M2 delle Dogane" if leans \
            else f"i soli totali {table}"
        why = f"{how}: con {given} nessun altro paese è possibile"
        if k in loose:
            why += " (categorie solo in parte fra quelle del paese)"
        out[k] = country, why

    for k, country in links.items():
        if k in can and k not in refused:
            out[k] = country, (reasons or {}).get(k, f"MEF II: pagato l'intero importo, utilizzatore finale {country}")
    for k, cands in can.items():
        if len(cands) == 1 and k not in out:
            said(k, next(iter(cands)), "numero e somma delle licenze")
    for k, country in counted.items():
        if k not in out:
            said(k, country, "numero delle licenze")
    if solver:
        found, proved, open_ = prove(countries, licences, {k: {out[k][0]} if k in out else c
                                                           for k, c in can.items()}, caps, exports,
                                    numbers)
        if not found and numbers:
            notes.append(f"{table}: con i numeri MEF il risolutore non trova una soluzione: provo senza")
            found, proved, open_ = prove(countries, licences, {k: {out[k][0]} if k in out else c
                                                               for k, c in can.items()}, caps, exports)
        if not found:
            notes.append(f"{table}: il risolutore non trova una soluzione entro il limite: "
                         "le sue dimostrazioni mancano")
        else:
            notes.append(f"{table}: {open_} licenze lasciate aperte dal limite di tempo del risolutore")
        for k, country in proved.items():
            said(k, country, "risolutore a vincoli")
    for k, (country, _) in out.items():
        can[k] = {country}
    return out, can, notes


def mef_links(db, years):
    """{licence id: country} for the licences a MEF II payment is surely of, over all years."""
    spelt = {}
    have = sorted((y for (y,) in db.execute("SELECT DISTINCT year FROM mae_a1")), reverse=True)
    data = {year: lc.of_year(db, year, spelt) for year in have}
    both = {year: {name: [c for c in (b7.get(name), b6.get(name)) if c] for name in {*b7, *b6}}
            for year, (_, b7, b6) in data.items()}
    pays = [p for year in have for p in lc.payments(db, year, spelt)]
    links, refused = lc.payment_links(pays, [a for year in have for a in data[year][0]], both)
    out = {}
    for k, some in links.items():
        sure = {x["country"] for x in some if x["grade"] == "forte"}
        if len(sure) == 1 and k[0] in years:
            out[k] = sure.pop()
    notes = [f"{c['year']} {c['name']} {c['date']} {lc.money(c['value'])}: MEF n. {p['number']} dice {p['country']}, "
             "che nei totali non ha le sue categorie: collegamento non usato"
             for p, c in refused if c["year"] in years]
    return out, notes


def customs_evidence(db, years):
    """({(year, country): what M2 says left}, {year: {licence id: exported}}) of the licences a
    Customs contract is surely of."""
    spelt = {}
    have = sorted((y for (y,) in db.execute("SELECT DISTINCT year FROM mae_a1")), reverse=True)
    licences = [a for year in have for a in lc.of_year(db, year, spelt)[0]]
    sent = lc.customs_totals(db, spelt)
    exports = collections.defaultdict(dict)
    for k, (degree, *_, by_year) in lc.customs(db, licences).items():
        if degree == "forte" and k[0] in years:
            for year, value in by_year.items():
                if year in sent:
                    exports[year][k] = value
    names = set(spelt.values())
    caps = {(year, name): sent[year][name] for year in exports for name in names}
    return caps, dict(exports)


def mef_numbers(db, years, licences, spelt):
    """({(firm, number): (country, candidate licence ids)}, notes) for the numbers of the
    applications of the years imported: each is one licence."""
    have = sorted(y for (y,) in db.execute("SELECT DISTINCT year FROM mae_a1"))
    paid = collections.defaultdict(list)
    for year in have:
        for p in lc.payments(db, year, spelt):
            paid[p["firm"], p["number"], p["country"]].append(p)
    by_number = collections.defaultdict(dict)
    for (firm, number, country), some in paid.items():
        net = sum(p["paid"] for p in lc.net_of_refunds(some))
        if net > 0:
            by_number[firm, number][country] = net
    out, notes = {}, []
    for (firm, number), countries in sorted(by_number.items()):
        its = [y for y in have if lc.NEW_NUMBER.get(y, number + 1) <= number]
        if not its or max(its) not in years:
            continue
        year = max(its)
        if len(countries) > 1:
            notes.append(f"MEF n. {number} ({year}): due paesi, {', '.join(sorted(countries))}: non usato")
            continue
        (country, net), = countries.items()
        cands = [a["id"] for a in licences[year] if a["firm"] == firm and a["value"] + TOLERANCE >= net]
        out[firm, number] = country, cands
    return out, notes


def prove_years(db, years, solver, mef=True, customs=True, every_number=True):
    """(({licence id: (country, why)}, {licence id: countries}), licences by year, notes)."""
    proven, can, licences, notes = {}, {}, {}, []
    spelt = {}
    links, refused = mef_links(db, years) if mef else ({}, [])
    caps, exports = customs_evidence(db, years) if customs else ({}, {})
    notes += refused
    years = sorted(years, reverse=True)  # the latest year names a nation
    tables = []
    for year in years:
        licences[year], b7, b6 = lc.of_year(db, year, spelt)
        for table, countries, coop in (("B7", b7, False), ("B6", b6, True)):
            pool = [a for a in licences[year] if bool(a["programme"]) == coop]
            tables.append((year, table, countries, coop, pool))
    numbers, said = mef_numbers(db, years, licences, spelt) if every_number else ({}, [])
    notes += said

    def run(solve, forced, reasons, asked):
        proven, can, said = {}, {}, []
        for year, table, countries, coop, pool in tables:
            ids = {a["id"] for a in pool}
            got, left, told = certain(countries, pool, table, solve and coop,
                                      {k: c for k, c in forced.items() if k in ids}, caps, exports,
                                      asked, reasons)
            proven.update(got)
            can.update(left)
            said += [f"{year} {n}" for n in told]
        return proven, can, said

    # A number only one licence can be fixes its country, which the totals then work with, and
    # that may leave another number with one licence: until nothing more follows.
    forced, reasons, refused_numbers = dict(links), {}, set()
    while numbers:
        _, can, _ = run(False, forced, reasons, None)
        everything = {a["id"]: can.get(a["id"], set()) for year in years for a in licences[year]}
        taken, refused_numbers = place_numbers(numbers, everything)
        new = {k: key for k, key in taken.items() if k not in forced}
        if not new:
            break
        for k, (firm, number) in new.items():
            country = numbers[firm, number][0]
            forced[k] = country
            reasons[k] = f"MEF II n. {number}: nessun'altra licenza può esserlo, utilizzatore finale {country}"
    notes += [f"MEF n. {key[1]} ({numbers[key][0]}): nessuna licenza libera può esserlo: non usato"
              for key in sorted(refused_numbers, key=lambda k: k[1])]
    asked = {key: v for key, v in numbers.items() if key not in refused_numbers}
    proven, can, said = run(solver, forced, reasons, asked)
    return (proven, can), licences, notes + said


def write(year, licences, proofs):
    proven, can = proofs
    path = lc.year_dir(year, ROOT) / "autorizzazioni-certe.tsv"
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(["anno", "operatore", "data", "euro", "categorie", "programma", "paese", "grado", "prova",
                    "paesi_possibili", "fonte", "pagina"])
        for a in licences:
            country, why = proven.get(a["id"], ("", ""))
            left = sorted(can.get(a["id"], ()))
            possible = "" if country else ", ".join(left) if len(left) <= lc.MAX_SHOWN else f"{len(left)} paesi"
            w.writerow([year, a["name"], a["date"], lc.money(a["value"]), " ".join(sorted(a["cats"])),
                        a["programme"] or "", country, "certo" if country else lc.UNKNOWN, why, possible,
                        a["file"], a["page"]])
    return path


def measured(path, years, proofs):
    """The tool's rows, and what is counted of them."""
    rows = lc.build(path, *years, proofs=proofs)
    r = lc.build.report
    both = [(r["alone"][k]["country"], {x["country"] for x in r["links"][k]}) for k in r["alone"] if k in r["links"]]
    human = collections.Counter()
    cases = ev.read_cases()
    for case in cases:
        if case["tipo"] == "licenza" and int(case["anno"]) in years:
            human[ev.licence(case, rows)[0] + (", caso dubbio" if case["dubbio"] else "")] += 1
    print("  " + ", ".join(f"{g} {sum(x['grado'] == g for x in rows)}" for g in lc.GRADES))
    # with proofs, a MEF link that disagrees is never made: the agreement would measure nothing
    agree = "" if proofs else (f"; totali da soli contro MEF: concordi "
                               f"{sum(paid == {t} for t, paid in both)} su {len(both)}")
    print(f"  determinate {sum(bool(x['paese']) for x in rows)}; ritirate {len(r['withdrawn'])}{agree}")
    print(f"  casi umani: {dict(human)}; numeri a una licenza sbagliata: {len(ev.misplaced(cases, rows))}")
    return rows


def compare(path, years, proofs):
    """The tool alone, the proofs alone, the tool fed with them."""
    proven = proofs[0]
    print("\nstrumento attuale")
    old = measured(path, years, None)
    print("strumento con le prove")
    new = measured(path, years, proofs)
    assert [(x["anno"], x["operatore"], x["data"], x["euro"]) for x in old] == \
        [(x["anno"], x["operatore"], x["data"], x["euro"]) for x in new]
    pairs = list(zip(old, new))
    print(f"\nprove da sole: certe {len(proven)}, di cui non determinate dallo strumento attuale e certe qui "
          f"{sum(not a['paese'] and b['grado'] == 'certo' for a, b in pairs)}")
    gained = [(a, b) for a, b in pairs if not a["paese"] and b["paese"]]
    lost = [(a, b) for a, b in pairs if a["paese"] and not b["paese"]]
    changed = [(a, b) for a, b in pairs if a["paese"] and b["paese"] and a["paese"] != b["paese"]]
    print(f"con le prove: determinate in più {len(gained)} "
          f"({sum(b['grado'] != 'certo' for _, b in gained)} oltre le certe), in meno {len(lost)}, "
          f"paese cambiato {len(changed)}")
    for label, some in (("persa", lost), ("cambiata", changed)):
        for a, b in some:
            print(f"  {label}: {a['anno']} {a['operatore']} {a['data']} {a['euro']}: "
                  f"{a['grado']} {a['paese']} -> {b['grado']} {b['paese']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("year", type=int, nargs="+")
    ap.add_argument("--senza-risolutore", action="store_true")
    ap.add_argument("--senza-mef", action="store_true", help="solo i totali")
    ap.add_argument("--senza-dogane", action="store_true")
    ap.add_argument("--senza-numeri", action="store_true")
    ap.add_argument("--confronto", action="store_true")
    args = ap.parse_args()
    path = ROOT / "site" / "armtrace.sqlite"
    db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    years = {y for (y,) in db.execute("SELECT DISTINCT year FROM mae_a1")}
    if missing := set(args.year) - years:
        raise SystemExit(f"anni non disponibili: {sorted(missing)}; ci sono {sorted(years)}")
    asked = set(args.year)
    proofs, licences, notes = prove_years(db, asked, not args.senza_risolutore, not args.senza_mef,
                                            not args.senza_dogane,
                                            not args.senza_numeri)
    db.close()
    unused = [n for n in notes if n.startswith("MEF n.")]
    print(*(n for n in notes if n not in unused), sep="\n")
    if unused:
        path_ = ROOT / "Out" / str(max(asked)) / "autorizzazioni-certe-scartati.txt"
        path_.write_text("\n".join(unused) + "\n", encoding="utf-8")
        print(f"{len(unused)} numeri MEF non usati: {path_}")
    for year in sorted(asked):
        n = sum(a["id"] in proofs[0] for a in licences[year])
        print(f"{write(year, licences[year], proofs)}: certe {n} su {len(licences[year])}")
    if args.confronto:
        compare(path, sorted(asked), proofs)


if __name__ == "__main__":
    main()
