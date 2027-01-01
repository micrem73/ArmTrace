#!/usr/bin/env python3
"""Which country each licence of MAE A1 went to, where that can be proved; no guesses.

    python3 tools/licence_proofs.py 2024 2025             # needs site/armtrace.sqlite; many minutes
    python3 tools/licence_proofs.py 2025 --paese cipro --azienda fiocchi

A licence is `certo` when every assignment puts it in that country that:
- gives each country of B7 (B6 for cooperation programmes) its number of licences, their sum and
  its categories;
- makes every MEF II authorisation number one licence and only one (maintainer, 2027-01-01): of
  the same company, of the year whose numbers it is among, worth at least what was paid under it
  (instalments), going to the number's end user, which is its destination (maintainer);
- gives no country more exports in a year than Customs prints for it (M2), over the licences a
  contract is surely of (amount and text; Customs' destination taken as the licence's).

No payment is linked to a licence because the amounts are equal. Everything else is
`non determinato`. Methods: bounds on each country's number and sum; a group of at most four
licences that alone makes a country's total; the numbers of licences of all countries together;
CP-SAT, one licence at a time, on B6 (on B7 it finds no solution at all, measured 2024-2025).
A time limit reached proves nothing.

Writes Out/<year>/autorizzazioni-certe.tsv, one row per licence. --paese, --numero, --materiale
and --azienda print the licences chosen; they combine. --senza-numeri and --senza-dogane leave a
constraint out; --senza-risolutore leaves CP-SAT out (no ortools needed).
"""
import argparse
import bisect
import collections
import csv
import itertools
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import licence_data as ld  # noqa: E402

UNKNOWN = "non determinato"
CERTAIN = "certo"
TOLERANCE = 5            # cents
SOLVER_TOLERANCE = 100   # looser than TOLERANCE: what cannot be done with it cannot without
# CP-SAT's own measure of work, not seconds: the same input gives the same answer anywhere.
SEARCH = 300.0           # to find one solution
PROOF = 1.0              # to prove one licence
MAX_GROUP = 4            # licences left in a country still searched as groups
ENOUGH = 3000            # solutions: past any use, stop looking
MAX_SHOWN = 5            # possible countries listed by name
MAX_PRINTED = 20         # chosen licences printed in full
DB = ROOT / "site" / "armtrace.sqlite"
GROUPS = {}              # by what is sought: two groups that make it, or all there are

class Subsets:
    """The groups of at most MAX_GROUP valued licences that make a sum, to TOLERANCE."""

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
        c, tol = self.c, range(-TOLERANCE, TOLERANCE + 1)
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

def by_groups(countries, licences, can):
    """Where at most MAX_GROUP licences are still to come to a country and one group alone makes
    what is left of its total, those are the country's. True where that takes something away."""
    changed = False
    for name, total in sorted(countries.items()):
        sure = [a for a in licences if can[a["id"]] == {name}]
        left, value = total["n"] - len(sure), total["value"] - sum(a["value"] for a in sure)
        if not 0 < left <= MAX_GROUP or value <= TOLERANCE:
            continue
        cands = [a for a in licences if name in can[a["id"]] and len(can[a["id"]]) > 1
                 and a["value"] <= value + TOLERANCE]
        held = frozenset().union(*(a["items"] for a in sure))
        now = {(a["id"], a["value"], a["items"]) for a in cands}
        ids = {a["id"] for a in cands}
        asked = (name, value, left, frozenset(total["items"]), held)
        seen = GROUPS.get(asked)
        # Candidates are only ever taken away: two groups still whole still make the total, and
        # where all groups were seen no new one can turn up among fewer candidates.
        if seen is None or not now <= seen[1] or (len(seen[0]) > 1 and not all(g <= ids for g in seen[0])):
            got = solutions(Subsets(cands), value, left, total["items"], held, 2)
            seen = GROUPS[asked] = ([frozenset(a["id"] for a in g) for g in got], frozenset(now))
        whole = [g for g in seen[0] if g <= ids]
        if len(whole) == 1 and len(seen[0]) == 1:
            for k in whole[0]:
                can[k] = {name}
                changed = True
    return changed


def deduce(countries, licences, can, caps, exports):
    """`narrow` and `by_groups` until neither takes anything away. False where the totals
    cannot be met."""
    while narrow(countries, licences, can, caps, exports):
        if not by_groups(countries, licences, can):
            return True
    return False

def certain(countries, licences, table, solver=False, links=None, caps=None, exports=None, numbers=None,
            reasons=None):
    """({licence id: (country, why)}, {licence id: countries not ruled out}, notes for a person)
    for the licences of one year's B7, or of its B6."""
    can, loose = domains(countries, licences)
    if not licences:
        return {}, {}, []
    links, caps, exports = links or {}, caps or {}, exports or {}
    # what the totals prove by themselves, to say which proofs lean on MEF
    alone, _, _ = certain(countries, licences, table) if links or caps or numbers else ({}, {}, [])
    refused = []
    if links:
        can, refused = with_links(countries, can, {"links": links, "values": {a["id"]: a["value"] for a in licences}})
    notes = [f"{table} {k}: il paese {links[k]} del numero MEF non sta con i totali: non usato" for k in refused]
    if caps:
        caps, exports, over, lost = with_caps(countries, licences, can, caps, exports)
        notes += [f"{table}: i totali non stanno con M2 {y} di {c}: il tetto non è usato" for y, c in over]
        notes += [f"{table} {k}: esportazioni Dogane oltre M2 di ogni paese possibile: collegamento non usato"
                  for k in lost]
    if not deduce(countries, licences, can, caps, exports) or (counted := by_numbers(countries, can)) is None:
        return {}, {}, [f"{table}: i totali non si possono soddisfare tutti insieme: nessuna certezza"]
    out = {}

    def said(k, country, how):
        leans = (links or caps or numbers) and (k not in alone or alone[k][0] != country)
        given = f"i totali {table}, i numeri MEF e M2 delle Dogane" if leans else f"i soli totali {table}"
        why = f"{how}: con {given} nessun altro paese è possibile"
        if k in loose:
            why += " (categorie solo in parte fra quelle del paese)"
        out[k] = country, why

    for k, country in links.items():
        if k in can and k not in refused:
            out[k] = country, (reasons or {}).get(k, f"MEF II: utilizzatore finale {country}")
    for k, cands in can.items():
        if len(cands) == 1 and k not in out:
            said(k, next(iter(cands)), "numero e somma delle licenze, o unico gruppo che dà il totale")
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

def mef_numbers(db, years, licences, spelt):
    """({(firm, number): (country, candidate licence ids)}, notes, {(firm, number): paid}) for the numbers of the
    applications of the years imported: each is one licence."""
    have = sorted(y for (y,) in db.execute("SELECT DISTINCT year FROM mae_a1"))
    paid = collections.defaultdict(list)
    for year in have:
        for p in ld.payments(db, year, spelt):
            paid[p["firm"], p["number"], p["country"]].append(p)
    by_number = collections.defaultdict(dict)
    for (firm, number, country), some in paid.items():
        net = sum(p["paid"] for p in ld.net_of_refunds(some))
        if net > 0:
            by_number[firm, number][country] = net
    out, notes, money = {}, [], {}
    for (firm, number), countries in sorted(by_number.items()):
        its = [y for y in have if ld.NEW_NUMBER.get(y, number + 1) <= number]
        if not its or max(its) not in years:
            continue
        year = max(its)
        if len(countries) > 1:
            notes.append(f"MEF n. {number} ({year}): due paesi, {', '.join(sorted(countries))}: non usato")
            continue
        (country, net), = countries.items()
        cands = [a["id"] for a in licences[year] if a["firm"] == firm and a["value"] + TOLERANCE >= net]
        out[firm, number] = country, cands
        money[firm, number] = net
    return out, notes, money

def customs_evidence(db, years):
    """({(year, country): what M2 says left}, {year: {licence id: exported}}) of the licences a
    Customs contract is surely of."""
    spelt = {}
    have = sorted((y for (y,) in db.execute("SELECT DISTINCT year FROM mae_a1")), reverse=True)
    licences = [a for year in have for a in ld.of_year(db, year, spelt)[0]]
    sent = ld.customs_totals(db, spelt)
    exports = collections.defaultdict(dict)
    for k, by_year in ld.customs(db, licences).items():
        if k[0] in years:
            for year, value in by_year.items():
                if year in sent:
                    exports[year][k] = value
    names = set(spelt.values())
    caps = {(year, name): sent[year][name] for year in exports for name in names}
    return caps, dict(exports)


def prove_years(db, years, solver, customs=True, every_number=True):
    """What is proved of the licences of `years`: a dict with `proven` {licence id: (country,
    why)}, `can` {licence id: countries not ruled out}, `licences` {year: [...]}, `totals`
    {(year, cooperation): countries}, `numbers` {licence id: (number, paid)} where only that
    licence can be that number, `notes`, `names` {spelling: country}."""
    spelt = {}
    years = sorted(years, reverse=True)  # the latest year names a nation
    licences, totals, tables = {}, {}, []
    for year in years:
        licences[year], b7, b6 = ld.of_year(db, year, spelt)
        for table, countries, coop in (("B7", b7, False), ("B6", b6, True)):
            totals[year, coop] = countries
            pool = [a for a in licences[year] if bool(a["programme"]) == coop]
            tables.append((year, table, countries, coop, pool))
    caps, exports = customs_evidence(db, years) if customs else ({}, {})
    numbers, notes, paid = mef_numbers(db, years, licences, spelt) if every_number else ({}, [], {})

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

    def place(can):
        everything = {a["id"]: can.get(a["id"], set()) for year in years for a in licences[year]}
        return place_numbers(numbers, everything)

    # A number only one licence can be fixes its country, which the totals then work with, and
    # that may leave another number with one licence: until nothing more follows.
    forced, reasons, refused = {}, {}, set()
    while numbers:
        taken, refused = place(run(False, forced, reasons, numbers)[1])
        new = {k: key for k, key in taken.items() if k not in forced}
        if not new:
            break
        for k, (firm, number) in new.items():
            country = numbers[firm, number][0]
            forced[k] = country
            reasons[k] = f"MEF II n. {number}: nessun'altra licenza può esserlo, utilizzatore finale {country}"
    notes += [f"MEF n. {key[1]} ({numbers[key][0]}): nessuna licenza libera può esserlo: non usato"
              for key in sorted(refused, key=lambda k: k[1])]
    asked = {key: v for key, v in numbers.items() if key not in refused}
    proven, can, said = run(solver, forced, reasons, asked)
    # the number of a licence is told only where no other licence can be it, and it has its country
    taken = place_numbers(asked, {a["id"]: can.get(a["id"], set()) for y in years for a in licences[y]})[0]
    linked = {k: (key[1], paid[key]) for k, key in taken.items()
              if proven.get(k, ("",))[0] == numbers[key][0]}
    names = {ld.mcp.plain(r["name"]): spelt[r["id"]]
             for r in ld.query(db, "SELECT name, id FROM country_name") if r["id"] in spelt}
    return {"proven": proven, "can": can, "licences": licences, "totals": totals, "numbers": linked,
            "notes": notes + said, "names": names}


def rows_of(found, urls):
    """One row per licence, A1's order, the latest year last."""
    out = []
    for year in sorted(found["licences"]):
        for a in found["licences"][year]:
            country, why = found["proven"].get(a["id"], ("", ""))
            left = sorted(found["can"].get(a["id"], ()))
            where = found["totals"][year, bool(a["programme"])].get(country)
            number, paid = found["numbers"].get(a["id"], ("", None))

            def link(file, page):
                return f"{urls[year, file]}#page={page}"

            out.append({
                "anno": year, "operatore": a["name"], "data": a["date"], "euro": ld.money(a["value"]),
                "categorie": " ".join(sorted(a["cats"])),
                "materiali": " | ".join(dict.fromkeys(m for m, _ in a["materials"] if m)),
                "programma": a["programme"] or "", "paese": country,
                "grado": CERTAIN if country else UNKNOWN, "prova": why,
                "paesi_possibili": "" if country else ", ".join(left) if len(left) <= MAX_SHOWN
                else f"{len(left)} paesi",
                "numero_mef": str(number), "pagato": "" if paid is None else ld.money(paid),
                "url_a1": link(a["file"], a["page"]),
                "url_b": link(where["file"], where["page"]) if where else ""})
    return out


def build(path, *years, solver=True, customs=True, every_number=True):
    """(rows, what `prove_years` found) for the years asked."""
    db = ld.sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)
    db.row_factory = ld.sqlite3.Row
    have = {y for (y,) in db.execute("SELECT DISTINCT year FROM mae_a1")}
    if missing := set(years) - have:
        raise SystemExit(f"anni non disponibili: {sorted(missing)}; ci sono {sorted(have)}")
    ld.NEW_NUMBER.update(new_numbers(db, have))
    found = prove_years(db, set(years), solver, customs, every_number)
    urls = {(r["year"], r["file"]): r["url"] for r in ld.query(db, "SELECT year, file, url FROM fonte")}
    db.close()
    return rows_of(found, urls), found


def new_numbers(db, have):
    """The first authorisation number of each year in the database, computed and stored for a
    year that has none yet (`licence_data.first_number`)."""
    spelt = {}
    if not set(have) - set(ld.NEW_NUMBER):
        return ld.NEW_NUMBER
    data = {y: (ld.of_year(db, y, spelt)[0],) for y in sorted(have, reverse=True)}
    pays = [p for y in sorted(have, reverse=True) for p in ld.payments(db, y, spelt)]
    numbers = dict(ld.NEW_NUMBER)
    for year, number in ld.add_numbers(data, pays, numbers).items():
        print(f"{year}: primo numero di autorizzazione calcolato, {number} "
              f"(salvato in {ld.NUMBERS.relative_to(ROOT)})")
    ld.write_numbers(numbers)
    return numbers


def select(rows, names, paese=None, numero=None, materiale=None, azienda=None):
    """The rows that meet every filter given. A country is met by any of its whole names,
    proved or among the possible ones; material and company by a part of their text."""
    plain = ld.mcp.plain
    wanted = plain(names.get(plain(paese), paese)) if paese else None
    return [r for r in rows
            if (not paese or wanted in map(plain, [r["paese"], *r["paesi_possibili"].split(", ")]))
            and (not numero or str(numero) == r["numero_mef"])
            and (not materiale or plain(materiale) in plain(r["materiali"]))
            and (not azienda or plain(azienda) in plain(r["operatore"]))]


def show(chosen, every):
    print(f"\n{len(chosen)} licenze scelte: {sum(r['grado'] == CERTAIN for r in chosen)} certe")
    ordered = sorted(chosen, key=lambda r: r["grado"] != CERTAIN)
    for r in ordered if every else ordered[:MAX_PRINTED]:
        print(f"\n--- {r['operatore']} · {r['data']} · {r['grado']} {r['paese']}")
        for key, value in r.items():
            if value and key not in ("operatore", "data", "grado", "paese"):
                print(f"{key}: {value}")
    if len(ordered) > MAX_PRINTED and not every:
        print(f"\n... stampate {MAX_PRINTED} di {len(ordered)}: --tutte per le altre")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("year", type=int, nargs="+")
    ap.add_argument("--paese")
    ap.add_argument("--numero", type=int, help="numero di autorizzazione (MEF)")
    ap.add_argument("--materiale")
    ap.add_argument("--azienda")
    ap.add_argument("--tutte", action="store_true", help="stampa tutte le licenze scelte")
    for flag in ("--senza-risolutore", "--senza-dogane", "--senza-numeri"):
        ap.add_argument(flag, action="store_true")
    args = ap.parse_args()
    rows, found = build(DB, *args.year, solver=not args.senza_risolutore, customs=not args.senza_dogane,
                        every_number=not args.senza_numeri)
    unused = [n for n in found["notes"] if n.startswith("MEF n.")]
    print(*(n for n in found["notes"] if n not in unused), sep="\n")
    for year in sorted(set(args.year)):
        path = ld.year_dir(year, ROOT) / "autorizzazioni-certe.tsv"
        mine = [r for r in rows if r["anno"] == year]
        with open(path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, rows[0], delimiter="\t", lineterminator="\n")
            w.writeheader()
            w.writerows(mine)
        print(f"{path}: certe {sum(r['grado'] == CERTAIN for r in mine)} su {len(mine)}, "
              f"con numero MEF {sum(bool(r['numero_mef']) for r in mine)}")
    if unused:
        path = ld.year_dir(max(args.year), ROOT) / "autorizzazioni-certe-scartati.txt"
        path.write_text("\n".join(unused) + "\n", encoding="utf-8")
        print(f"{len(unused)} numeri MEF non usati: {path}")
    asked = {k: getattr(args, k) for k in ("paese", "numero", "materiale", "azienda")}
    if any(asked.values()):
        show(select(rows, found["names"], **asked), args.tutte)


if __name__ == "__main__":
    main()
