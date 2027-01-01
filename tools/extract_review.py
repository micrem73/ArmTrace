#!/usr/bin/env python3
"""The extraction next to the source pages, for a person to review.

    python3 tools/extract_review.py 2025
        -> Out/<year>/extract-review.html

Reads `Out/<year>/armtrace-<year>.sqlite` (ExtractTables.py) and renders the
chosen source pages beside the rows read from each. Per table: rows by kind,
every check that is not a PASS, and for a FAIL on a subtotal the lines whose
value equals the gap (a hint for the reviewer, never applied).

The full page (review stop C) asks a person only what the agents cannot
settle: the values the reader could not take as printed and the printed
figures that do not add up, each with an answer kept in the browser and
copied out as text. A sample of the tables (`--sample N`, drawn by authority
and seeded by the year; the pilot tables passed stop B) is shown beside its
pages with each table's `table-importer` verdict, to look at if wished: the
agents judged every table (DECISIONS.md 2026-12-25).
"""
import argparse
import base64
import html
import json
import random
import re
import sqlite3
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import extract, layout, source, views  # noqa: E402

# Pages that show each reading rule at work (2025 pilot).
DEFAULT_PAGES = {
    "MAE/T2": [27],
    "DIFESA/4": [254, 256],
    "DOG/A1C2/M1": [858, 859, 867],
    "MEF/EE": [287, 289, 327],
    "MAE/A1": [70, 147, 185, 606],
    "MAE/A2": [607, 611],
    "MEF/II": [393, 427],
    "DOG/A1C2/M": [471, 742],
}

CSS = """
body{font:14px/1.45 system-ui,sans-serif;margin:16px;color:#1d1d1f;background:#fff}
h1{font-size:22px}h2{font-size:18px;margin-top:40px;border-top:2px solid #ccc;padding-top:12px}
h3{font-size:15px;margin:24px 0 6px}.pair{display:flex;gap:16px;align-items:flex-start;flex-wrap:wrap}
.pair img{max-width:min(560px,100%);border:1px solid #bbb}.rows{flex:1;min-width:320px;overflow-x:auto}
table{border-collapse:collapse;font-size:12px}td,th{border:1px solid #ddd;padding:2px 5px;vertical-align:top}
th{background:#f3f3f3;text-align:left}.k-group td{background:#eef4ff;font-weight:600}
.k-subtotal td{background:#fff6dc}.k-total td{background:#ffe4e4;font-weight:600}
.FAIL{color:#b00020;font-weight:600}.ROUNDING{color:#8a5a00}.PRINT{color:#8a5a00}.UNCHECKED{color:#555}.PASS{color:#0a6b2d}
.note{color:#555;font-size:12px}code{background:#f3f3f3;padding:0 3px}
.pair img.big{max-width:min(760px,50%);position:sticky;top:0}
@media (max-width:900px){.pair img.big{max-width:100%;position:static}}
.todo{background:#f5f7fa;border:1px solid #d7dde4;padding:10px 16px;max-width:900px}
.todo li{margin:6px 0}.ask{margin:6px 0 10px;padding:8px 10px;background:#f5f7fa;border-left:3px solid #6b7c93;max-width:900px}
.answer{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin:8px 0}
.answer input[type=text]{flex:1;min-width:240px;font:inherit;padding:3px 6px}
.answer.ok{background:#e8f4ec}.answer.problem{background:#fdeaea}
.item{border-top:1px solid #ddd;padding-top:8px;margin-top:14px}
details{margin:6px 0}summary{cursor:pointer;color:#33507a}
#copy{font:inherit;padding:4px 12px}#copied{color:#0a6b2d;margin-left:8px}
"""


def page_image(year, key, pdf_page, dpi=80):
    for sp in source.table_pages(year, key):
        if sp.pdf_page == pdf_page:
            pix = sp.page.get_pixmap(dpi=dpi, clip=sp.clip)
            return base64.b64encode(pix.tobytes("png")).decode()
    return None


def view_table(view, labels, pdf_page):
    """The rebuilt rows of one page: what the database alone gives back."""
    out = ["<table><tr>" + "".join(f"<th>{html.escape(x)}</th>" for x in labels) + "</tr>"]
    for row in (r for r in view if r["pdf_page"] == pdf_page):
        cells = row["cells"]
        if row["kind"] == "group":
            cells = [cells[0]] + [""] * (len(labels) - 1)
        elif row["kind"] == "summary":
            cells = [cells[0], cells[1]] + [""] * (len(labels) - 2)
        flags = [c for c in row["checks"] if c[3] != "PASS"]
        note = "".join(f"<br><span class='{c[3]}'>{c[3]}: rows give {c[2]}</span>"
                       for c in flags)
        out.append(f'<tr class="k-{row["kind"]}">' + "".join(
            f"<td>{html.escape(str(c))}</td>" for c in cells[:len(labels)])
            + (f"<td>{note}</td>" if note else "") + "</tr>")
    return "\n".join(out) + "</table>"


def gap_hints(db, name, key, check, printed, computed):
    """Facts of the failing group whose value equals the gap."""
    if not check.startswith("subtotal p") or computed is None:
        return ""
    gap = Decimal(str(computed)).quantize(Decimal("0.01")) - extract.gra.parse_number(printed)
    group = re.search(r"\((.+)\)$", check)
    view = db.execute("SELECT definition FROM view_def WHERE table_key=?", (key,)).fetchone()
    if not group or not view:
        return ""
    definition = json.loads(view[0])
    cols = [c for c in definition["summed"]]
    # MAE A1: a gap is often one EUR line's Ammontare (its EURO printed blank).
    amounts = cols + [c for c in ("ammontare",) if c not in cols]
    present = {d[1] for d in db.execute(f"PRAGMA table_info({name})")}
    amounts = [c for c in amounts if c in present]
    hits = db.execute(
        f"SELECT pdf_page, {', '.join(c + '_raw' for c in amounts)} FROM {name} "
        f"WHERE {definition['group']}=? AND ("
        + " OR ".join(f"abs({c} - ?) < 0.005" for c in amounts) + ")",
        (group[1], *[float(gap)] * len(amounts))).fetchall()
    if not hits:
        return f" gap {gap}; no single line of {html.escape(group[1])} equals it"
    return (f" gap {gap}; lines of {html.escape(group[1])} worth it: "
            + "; ".join(f"p{h[0]} " + " ".join(f"{c} {v or '–'}" for c, v in zip(amounts, h[1:]))
                        for h in hits))


def failing_pages(db, name, key):
    """Pages of every FAIL: the subtotal's page, the lines worth its gap, the summary."""
    pages = set()
    for check, printed, computed in db.execute(
            "SELECT check_name, printed, computed FROM check_result "
            "WHERE table_key=? AND status='FAIL'", (key,)).fetchall():
        if check.startswith("subtotal p"):
            pages.add(int(check.split()[1][1:]))
            pages.update(int(p) for p in re.findall(r"\bp(\d+) ", gap_hints(
                db, name, key, check, printed, computed)))
        else:
            pages.update(p for (p,) in db.execute(
                "SELECT DISTINCT pdf_page FROM printed_figure WHERE table_key=? "
                "AND kind!='subtotal'", (key,)))
    return pages


def sample_pages(year, key):
    """First, middle and last page of a table with no pages chosen for it."""
    pdf = [sp.pdf_page for sp in source.table_pages(year, key)]
    return sorted({pdf[0], pdf[len(pdf) // 2], pdf[-1]}) if pdf else []



ANSWER_JS = """
<script>
(function () {
  const KEY = "extract-review-" + document.body.dataset.year;
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(KEY) || "{}"); } catch (e) {}
  const store = () => { try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch (e) {} };
  document.querySelectorAll(".answer").forEach((box) => {
    const id = box.dataset.id, a = saved[id] || {};
    const note = box.querySelector("input[type=text]");
    box.querySelectorAll("input[type=radio]").forEach((r) => { r.checked = r.value === a.v; });
    note.value = a.note || "";
    const paint = () => { box.className = "answer " + ((saved[id] || {}).v || ""); };
    paint();
    box.addEventListener("input", () => {
      const r = box.querySelector("input[type=radio]:checked");
      saved[id] = { v: r ? r.value : "", note: note.value.trim() }; store(); paint();
    });
  });
  document.getElementById("copy").addEventListener("click", () => {
    const lines = [...document.querySelectorAll(".answer")].map((box) => {
      const a = saved[box.dataset.id] || {};
      return box.dataset.id + ": " + (a.v || "not answered") + (a.note ? " - " + a.note : "");
    });
    const text = lines.join("\\n");
    const done = () => { document.getElementById("copied").textContent = "Copied: paste it in the chat."; };
    navigator.clipboard.writeText(text).then(done, () => {
      const t = document.getElementById("answers"); t.hidden = false; t.value = text; t.select(); });
  });
})();
</script>
"""


def answer(item):
    """OK / problem for one item, and a note."""
    i = html.escape(item, quote=True)
    return (f"<div class='answer' data-id='{i}'><label><input type='radio' name='{i}' value='ok'> "
            "OK</label><label><input type='radio' name='{0}' value='problem'> Problem</label>"
            "<input type='text' placeholder='what is wrong (row, value, page)'></div>").replace("{0}", i)


def tally(db):
    """Printed figures by status, for the year."""
    return dict(db.execute("SELECT status, count(*) FROM check_result GROUP BY 1"))


def table_part(db, year, key, wanted, failing=True):
    """One table: its pages, each beside the rows the database gives back."""
    out = []
    name = extract.sql_name(key)
    view, labels = [], []
    if db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone():
        spec = extract.specs(year)[key]
        # A multi-year layout has no as-printed view: its page shows the rows only.
        view = views.render(*views.from_db(db, key, year), spec) if spec.printed_view else []
        labels = [x for (x,) in db.execute(
            "SELECT label_it FROM column_def WHERE table_key=? ORDER BY ordinal", (key,))]
    else:
        db.execute(f"CREATE TEMP TABLE IF NOT EXISTS {name} (pdf_page INTEGER, printed_page INTEGER)")
    pages = set(wanted) | (failing_pages(db, name, key) if failing else set())
    for p in sorted(pages):
        img = page_image(year, key, p, dpi=120)
        printed = db.execute(f"SELECT printed_page FROM {name} WHERE pdf_page=? LIMIT 1",
                             (p,)).fetchone()
        out.append(f"<h3>{html.escape(key)}, PDF page {p}"
                   + (f" (printed {printed[0]})" if printed else "") + "</h3><div class='pair'>")
        if img:
            out.append(f"<img class='big' alt='source page {p}' src='data:image/png;base64,{img}'>")
        body = view_table(view, labels, p) if view else (
            "<p class='note'>This table spans several years and has no as-printed view: "
            "check its rows in the explorer.</p>")
        out.append(f"<div class='rows'>{body}</div></div>")
    return out


def verdicts(year):
    """{action: [keys]} of every table, from `import_queue.py`: `done` is a
    `table-importer` PASS on the table's current content."""
    import import_queue
    specs = extract.specs()
    out = {}
    for key in source.table_keys(year):
        action, _reason, _ = import_queue.action_of(year, key, specs)
        out.setdefault(action, []).append(key)
    return out


def review_page(year, keys, path, db_path=None):
    """Review stop C: what the reviewer should look at, in order, with an answer each."""
    db = sqlite3.connect(db_path or layout.year_dir(year) / f"armtrace-{year}.sqlite")
    by_action = verdicts(year)
    action_of = {k: a for a, ks in by_action.items() for k in ks}
    t = tally(db)
    n_tables = db.execute("SELECT count(DISTINCT table_key) FROM column_def").fetchone()[0]
    issues = db.execute("SELECT table_key, pdf_page, kind, detail FROM extract_issue "
                        "ORDER BY table_key, pdf_page").fetchall()
    bad = db.execute("SELECT table_key, check_name, printed, computed, status FROM check_result "
                     "WHERE status IN ('FAIL', 'PRINT') ORDER BY table_key").fetchall()
    known = {}
    for line in (Path(__file__).resolve().parent.parent / "lib/data/known.tsv").read_text(
            encoding="utf-8").splitlines():
        f = line.split("\t")
        if len(f) >= 5 and not line.startswith("#") and f[0] != "table":
            known[(f[0], f[1])] = f[4]
    out = [f"<!doctype html><meta charset='utf-8'><title>Import review {year}</title>"
           f"<style>{CSS}</style><body data-year='{year}'><h1>Import review, {year}</h1>",
           f"<p>{n_tables} tables are in the database. Of their printed totals, subtotals "
           f"and summary lines, {t.get('PASS', 0)} equal the sum of their rows and "
           f"{t.get('ROUNDING', 0)} differ by rounding only. {t.get('UNCHECKED', 0)} have "
           "no rows to add up (such as <i>Restanti operatori</i>) and cannot be checked. "
           "Nothing to do on those.</p>"
           f"<p>Every table was compared with its pages by a <code>table-importer</code> agent: "
           f"{len(by_action.get('done', []))} of {sum(map(len, by_action.values()))} pass on "
           "their current content"
           + "".join(f"; {html.escape(a)}: {', '.join(map(html.escape, ks))}"
                     for a, ks in sorted(by_action.items()) if a != "done")
           + ". No table needs a person's row-by-row look.</p>",
           "<div class='todo'><b>What to check</b><ol>"
           f"<li><a href='#issues'>{len(issues)} values the reader flagged</a>: is the value "
           "stored right?</li>"
           f"<li><a href='#sums'>{len(bad)} printed figures that do not add up</a>: already "
           "decided; confirm, or say if you disagree.</li>"
           f"<li><a href='#sample'>{len(keys)} tables beside their pages</a>: optional, to see "
           "what the agents judged.</li></ol>"
           "Mark each item OK or Problem (with a note), then "
           "<button id='copy' type='button'>copy my answers</button><span id='copied'></span>"
           "<textarea id='answers' hidden rows='6' style='width:100%'></textarea>"
           "<br><span class='note'>Answers stay in this browser until you copy them.</span>"
           "</div>"]

    out.append(f"<h2 id='issues'>1. {len(issues)} values the reader flagged</h2>"
               "<div class='ask'><b>Check:</b> on the page, is the value stored as shown? "
               "<i>undecoded</i>: characters the PDF's font does not name, kept as printed. "
               "<i>carry</i>: a name cut at the page foot, joined to its group.</div>")
    for k, p, kind, detail in issues:
        item = f"{k} p{p} {kind}: {detail}"
        out.append(f"<div class='item'><b>{html.escape(k)}</b>, page {p}, "
                   f"<i>{html.escape(kind)}</i>: <code>{html.escape(detail)}</code>"
                   "<details><summary>show the page</summary>")
        out += table_part(db, year, k, [p], failing=False)
        out.append("</details>" + answer(item) + "</div>")

    out.append(f"<h2 id='sums'>2. {len(bad)} printed figures that do not add up</h2>"
               "<div class='ask'>Decided on 31 October: these are kept as printed. MAE C1 "
               "and E print amounts their rows do not carry (FAIL, kept); MAE T16 has an "
               "error in the print (PRINT). <b>Check:</b> only whether you still agree.</div>")
    for k in dict.fromkeys(r[0] for r in bad):
        rows = [r for r in bad if r[0] == k]
        out.append(f"<div class='item'><b>{html.escape(k)}</b><table><tr><th>figure</th>"
                   "<th>printed</th><th>rows give</th><th>status</th></tr>")
        for _k, check, printed, computed, status in rows:
            hint = gap_hints(db, extract.sql_name(k), k, check, printed, computed) \
                if status == "FAIL" else ""
            why = known.get((k, check), "")
            out.append(f"<tr><td>{html.escape(check)}<span class='note'>{hint}"
                       f"{(' - ' + html.escape(why)) if why else ''}</span></td><td>{printed}</td>"
                       f"<td>{computed if computed is not None else ''}</td>"
                       f"<td class='{status}'>{status}</td></tr>")
        out.append("</table><details><summary>show the pages</summary>")
        out += table_part(db, year, k, [], failing=True)
        out.append("</details>" + answer(k + " sums") + "</div>")
    out.append(f"<h2 id='sample'>3. {len(keys)} tables beside their pages (optional)</h2>"
               "<div class='ask'>Drawn at random. Each page beside the rows the database gives "
               "back: headings blue, subtotals yellow, totals red; a total the rows do not "
               "give shows the rows' sum beside it. The agent's verdict is under each "
               "table's name.</div>")
    for key in keys:
        name = extract.sql_name(key)
        n = db.execute(f"SELECT count(*) FROM {name}").fetchone()[0] if db.execute(
            "SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone() else 0
        st = dict(db.execute("SELECT status, count(*) FROM check_result WHERE table_key=? "
                             "GROUP BY 1", (key,)))
        sums = (f"{st.get('PASS', 0)} of {sum(st.values())} printed figures add up"
                if st else "no printed figures to check")
        pages = sample_pages(year, key)
        out.append(f"<div class='item'><h2 style='border:0;margin-top:8px'>{html.escape(key)}</h2>"
                   f"<p class='note'>Agent: <b>{'PASS' if action_of.get(key) == 'done' else html.escape(action_of.get(key, '?'))}</b>. "
                   f"{n} rows; {sums}; pages shown: first, middle, last "
                   f"({', '.join(map(str, pages))}).</p>")
        out += table_part(db, year, key, pages, failing=False)
        out.append("</div>")

    out.append(ANSWER_JS)
    path.write_text("\n".join(out), encoding="utf-8")
    print(f"wrote {path}")


def sample(year, n, skip):
    """`n` tables not in `skip`, spread over the authorities, seeded by the year."""
    keys = [k for k in source.table_keys(year) if k in extract.specs() and k not in skip]
    rng, out, groups = random.Random(int(year)), [], {}
    for k in keys:
        groups.setdefault(k.split("/")[0], []).append(k)
    for g in groups.values():
        rng.shuffle(g)
    while len(out) < n and any(groups.values()):
        for g in sorted(groups):
            if groups[g] and len(out) < n:
                out.append(groups[g].pop())
    return out


def build(year, pages, path, db_path=None):
    db = sqlite3.connect(db_path or layout.year_dir(year) / f"armtrace-{year}.sqlite")
    out = [f"<!doctype html><meta charset='utf-8'><title>Extraction review {year}</title>"
           f"<style>{CSS}</style><h1>Extraction review, {year}</h1>",
           "<p class='note'>Each source page beside the table as the database rebuilds "
           "it (lib/views.py): the facts, with headings, subtotals and totals put back "
           "from the printed figures. Group headings blue, subtotals yellow, totals red; "
           "where a figure and its rows disagree, the rows' sum is shown beside it. "
           "Every check that is not a PASS is listed.</p>"]
    for key, wanted in pages.items():
        name = extract.sql_name(key)
        wanted = wanted or sample_pages(year, key)
        view, labels = [], []
        if db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (name,)).fetchone():
            spec = extract.specs(year)[key]
            # A multi-year layout has no as-printed view: its page shows the rows only.
            view = views.render(*views.from_db(db, key, year), spec) if spec.printed_view else []
            labels = [x for (x,) in db.execute(
                "SELECT label_it FROM column_def WHERE table_key=? ORDER BY ordinal", (key,))]
        else:
            # Refused: no rows, only the reason and the pages it was refused on.
            db.execute(f"CREATE TEMP TABLE {name} (pdf_page INTEGER, printed_page INTEGER)")
        kinds = {}
        for row in view:
            kinds[row["kind"]] = kinds.get(row["kind"], 0) + 1
        kinds = sorted(kinds.items())
        checks = db.execute("SELECT check_name, printed, computed, status FROM check_result "
                            "WHERE table_key=?", (key,)).fetchall()
        issues = db.execute("SELECT pdf_page, kind, detail FROM extract_issue "
                            "WHERE table_key=?", (key,)).fetchall()
        tally = {}
        for c in checks:
            tally[c[3]] = tally.get(c[3], 0) + 1
        out.append(f"<h2>{html.escape(key)} <code>{name}</code></h2>")
        out.append("<p>Rows: " + ", ".join(f"{k} {n}" for k, n in kinds)
                   + ". Checks: " + (", ".join(f"<span class='{s}'>{s} {n}</span>"
                                               for s, n in sorted(tally.items()))
                                     or "none printed") + f". Issues: {len(issues)}.</p>")
        bad = [c for c in checks if c[3] != "PASS"]
        if bad:
            out.append("<table><tr><th>check</th><th>printed</th><th>from the rows</th>"
                       "<th>status</th></tr>")
            for c in bad:
                hint = gap_hints(db, name, key, *c[:3]) if c[3] == "FAIL" else ""
                out.append(f"<tr><td>{html.escape(c[0])}{hint}</td><td>{c[1]}</td>"
                           f"<td>{c[2] or ''}</td><td class='{c[3]}'>{c[3]}</td></tr>")
            out.append("</table>")
        for p, kind, detail in issues:
            out.append(f"<p class='note'>issue p{p} {kind}: {html.escape(detail)}</p>")
        for p in sorted(set(wanted) | failing_pages(db, name, key)):
            img = page_image(year, key, p)
            printed = db.execute(f"SELECT printed_page FROM {name} WHERE pdf_page=? LIMIT 1",
                                 (p,)).fetchone()
            out.append(f"<h3>PDF page {p}" + (f", printed {printed[0]}" if printed else "")
                       + "</h3><div class='pair'>")
            if img:
                out.append(f"<img alt='source page {p}' src='data:image/png;base64,{img}'>")
            body = view_table(view, labels, p) if view else ""
            notes = db.execute("SELECT text FROM table_note WHERE table_key=? AND pdf_page=?",
                               (key, p)).fetchall()
            if notes:
                body += "<p class='note'>Note: " + html.escape(" ".join(n[0] for n in notes)) + "</p>"
            out.append(f"<div class='rows'>{body}</div></div>")
    path.write_text("\n".join(out), encoding="utf-8")
    print(f"wrote {path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("year")
    parser.add_argument("--only", action="append", help="one table (repeatable), "
                        "written to Out/.work/<year>/ so the full page is kept")
    parser.add_argument("--db", type=Path, help="read this database (a table's own, "
                        "tools/import_queue.py) instead of Out/<year>/'s")
    parser.add_argument("--html", type=Path, help="write the page here")
    parser.add_argument("--sample", type=int, default=12,
                        help="tables drawn for the full page, the pilot ones left out (default 12)")
    args = parser.parse_args()
    if args.only:
        build(args.year, {k: DEFAULT_PAGES.get(k, []) for k in args.only},
              args.html or layout.work_year(args.year) / "extract-review-only.html",
              args.db)
    else:
        review_page(args.year, sample(args.year, args.sample, DEFAULT_PAGES),
                    layout.year_dir(args.year) / "extract-review.html")
