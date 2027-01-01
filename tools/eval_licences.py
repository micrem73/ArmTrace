#!/usr/bin/env python3
"""Measure tools/licence_proofs.py against licences reconstructed by people.

    python3 tools/eval_licences.py     # needs site/armtrace.sqlite; many minutes
    python3 tools/eval_licences.py --senza-risolutore   # a few minutes, no CP-SAT

Cases: tests/evals/licences-human.tsv. Only the years the database holds are measured; the
rest are counted and wait for their import. A case marked `dubbio` is shown apart, never
counted as truth. A measurement, not a test: it always exits 0.
"""
import collections
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import licence_data as ld  # noqa: E402
import licence_proofs as lp  # noqa: E402

CASES = ROOT / "tests" / "evals" / "licences-human.tsv"
DB = ROOT / "site" / "armtrace.sqlite"


def read_cases(path=CASES):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader((line for line in f if not line.startswith("#")), delimiter="\t"))


def of_firm(case, row):
    return case["ditta"] in row["operatore"].upper()


def same_licence(case, row):
    return (of_firm(case, row) and row["anno"] == int(case["anno"])
            and row["data"] == case["data"] and row["euro"] == case["euro"])


def licence(case, rows, names):
    """How the tool's row compares with what people say of the same licence."""
    found = [r for r in rows if same_licence(case, r)]
    if len(found) != 1:
        return "licenza non trovata", ""
    r = found[0]
    said = f"{r['grado']} {r['paese']} {r['numero_mef']}".strip()
    if not r["paese"]:
        return "non determinato", said
    if ld.mcp.plain(r["paese"]) not in {ld.mcp.plain(names.get(ld.mcp.plain(c), c)) for c in case["paese"].split(",")}:
        return "discorde", said
    same = set(r["numero_mef"].split()) == set(case["numero"].split())
    return ("concorde" if same else "concorde sul paese"), said


def misplaced(cases, rows):
    """Numbers the tool gives to one licence while people are sure they are another's."""
    sure = [c for c in cases if c["tipo"] == "licenza" and c["certezza"] == "certa" and not c["dubbio"]]
    out = []
    for r in rows:
        for number in r["numero_mef"].split():
            theirs = [c for c in sure if number in c["numero"].split() and of_firm(c, r)]
            if theirs and not any(same_licence(c, r) for c in theirs):
                out.append(f"{number}: {r['operatore']} {r['data']} {r['euro']}")
    return out


def in_database(case, db):
    """Whether the payment or customs passage people quote is in the year's tables."""
    year, value = int(case["anno"]), ld.cents(float(case["euro"]))
    company = f"%{case['ditta']}%"
    if case["tipo"] == "pagamento":
        rows = db.execute(
            "SELECT p.totale FROM mef_ii p JOIN mef_ii h ON h.year = p.year AND h.row_ord = p.riga_autorizzazione "
            "JOIN company c ON c.id = h.id_ditta "
            "WHERE p.year = ? AND c.name LIKE ? AND h.numero_autorizzazione = ?", (year, company, case["numero"]))
        return any(ld.cents(v) == value for (v,) in rows)
    rows = [ld.cents(v) for (v,) in db.execute(
        "SELECT m.stato_avanzamento_annuale_euro FROM dog_a1c2_m m JOIN company c ON c.id = m.id_ditta "
        "WHERE m.year = ? AND c.name LIKE ?", (year, company))]
    return value in rows or value == sum(rows)  # one line, or the year's total


def main():
    cases = read_cases()
    db = ld.sqlite3.connect(f"{DB.as_uri()}?mode=ro", uri=True)
    years = {y for (y,) in db.execute("SELECT DISTINCT year FROM mae_a1")}
    rows, found = lp.build(DB, *years, solver="--senza-risolutore" not in sys.argv[1:])
    counts = collections.Counter()
    for case in cases:
        if case["tipo"] != "licenza":
            continue
        what = f"{case['data'] or case['anno']} {case['euro']} {case['certezza']} {case['paese']} {case['numero']}"
        if int(case["anno"]) not in years:
            counts["anno non importato"] += 1
            continue
        result, said = licence(case, rows, found["names"])
        counts[f"{result}, caso dubbio" if case["dubbio"] else result] += 1
        print(f"{result}: {what} | strumento: {said or '-'}" + (f" | dubbio: {case['dubbio']}" if case["dubbio"] else ""))
    print("\nlicenze:", ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    wrong = misplaced(cases, rows)
    print(f"numeri dati a una licenza diversa da quella certa: {len(wrong)}", *wrong, sep="\n  ")
    for kind in ("pagamento", "dogana"):
        mine = [c for c in cases if c["tipo"] == kind]
        here = [c for c in mine if int(c["anno"]) in years]
        missing = [c for c in here if not in_database(c, db)]
        print(f"{kind}: {len(here) - len(missing)} nel database su {len(here)} degli anni importati "
              f"({len(mine) - len(here)} di altri anni)")
        for c in missing:
            print(f"  non trovato: {c['anno']} {c['numero']} {c['euro']} {c['dubbio']}")
    db.close()


if __name__ == "__main__":
    main()
