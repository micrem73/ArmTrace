#!/usr/bin/env python3
"""Score how well Claude answers questions through the ArmTrace MCP server.

    python3 tools/build_site.py
    python3 tools/eval_questions.py 2025 [--jobs 4] [--only ID] [--model M]

Each question of tests/evals/questions-<year>.tsv goes to a headless Claude (`claude -p`)
whose only tools are the server's (mcp_server/armtrace_mcp.py): no shell, no files, no
project settings. A `valore` answer is ok when it states every expected value (figures to
1 %, so "7,72 miliardi" counts; counts under 10.000 exactly). An `ambigua` or `assente`
answer that does not state them is `leggi`: a person reads it. A figure that is right by
this test can still be badly explained, so read a sample of the ok ones too.

Also records whether the answer showed its SQL and linked an official page, and the amounts
it states that no tool result holds (invented, or added up by the model): to read, not a failure. Writes
Out/.work/<year>/eval-questions/results.tsv and each answer beside it. Exit 1 on a wrong
answer or an error. Costs tokens: not part of `make check`. Run it after changing the
server, descrizioni.tsv or the model.
"""
import argparse
import contextlib
import csv
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from lib import layout  # noqa: E402

TIMEOUT = 600
TOOLS = ",".join(f"mcp__armtrace__{t}" for t in ("cerca", "descrivi", "interroga", "collega"))
NUMBER = re.compile(r"(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d{1,3}(?:,\d{3}){2,}(?:\.\d+)?|\d+(?:[.,]\d+)?)"
                    r"\s*(?:di\s+)?(miliard\w*|mld|mrd|milion\w*|mln|mio|mila)?", re.I)
_FIGURE = r"\d+(?:[.,]\d+)*(?:\s*(?:di\s+)?(?:miliard\w*|mld|mrd|milion\w*|mln|mio)\b)?"
# A figure is money when € stands before it, "€" or "euro" after it, or it is in millions.
AMOUNT = re.compile(rf"(?<![\d.,])(?P<figure>{_FIGURE})", re.I)
MINUS = re.compile(r"(?<![\w])[-−]\s*\**\s*(?:€\s*)?\d|negativ|\bmeno\s+(?:€\s*)?\d", re.I)
MONEY_AFTER = re.compile(r"\**\s*(?:di\s+)?(?:€|euro\b)", re.I)
UNIT = {"mil": 1e6, "mln": 1e6, "mio": 1e6, "mld": 1e9, "mrd": 1e9}


def questions(year):
    with open(ROOT / "tests" / "evals" / f"questions-{year}.tsv", encoding="utf-8", newline="") as f:
        return list(csv.DictReader((x for x in f if not x.startswith("#")), delimiter="\t"))


def figures(text):
    """Every number the text states, in units: `1.234,5`, `7,72 miliardi`, `€ 385 mln`."""
    found = []
    for digits, unit in NUMBER.findall(text):
        if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", digits):
            digits = digits.replace(".", "").replace(",", ".")
        elif digits.count(",") > 1:
            digits = digits.replace(",", "")
        else:
            digits = digits.replace(",", ".")
        unit = unit.lower()
        scale = (1e3 if unit == "mila" else 1e9 if unit.startswith("miliard")
                 else UNIT.get(unit[:3], 1))
        found.append(float(digits) * scale)
    return found


def plain(text):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"(?<=[A-Za-z])\.", "", text)  # S.p.A. and SpA are one name
    return " ".join(text.lower().split())


def prose(answer):
    """The answer without its code and links: a figure there is not stated to the reader."""
    return re.sub(r"```.*?```|`[^`]*`|https?://\S+", " ", answer, flags=re.S)


def states(answer, value):
    try:
        want = float(value)
    except ValueError:
        return plain(value) in plain(prose(answer))
    if want < 0 and not MINUS.search(prose(answer)):
        return False  # figures() reads no sign: a loss must be said to be one
    want = abs(want)
    slack = 0 if want == int(want) and want < 10_000 else want * 0.01
    return any(abs(got - want) <= slack for got in figures(prose(answer)))


def returned(results):
    """Every number the tools' results hold, as values or inside their printed text."""
    found = []

    def walk(x):
        if isinstance(x, dict):
            x = list(x.values())
        if isinstance(x, list):
            for y in x:
                walk(y)
        elif isinstance(x, str):
            found.extend(figures(x))
        elif isinstance(x, (int, float)):
            found.append(float(x))

    for text in results:
        try:
            walk(json.loads(text))
        except json.JSONDecodeError:
            walk(text)
    return [abs(x) for x in found]


def verdict(question, answer, missing):
    """The score, and wrong whatever it says if an amount was not computed by a query."""
    return "SBAGLIATA" if missing else score(question, answer)


def unsupported(answer, results):
    """The amounts of money the answer states that no tool result holds: invented, or
    computed by the model (a sum it did itself). To 1 euro; 1 % when abbreviated."""
    have = returned(results)
    missing = []
    text = prose(answer)
    for found in AMOUNT.finditer(text):
        said = found["figure"]
        if not (re.search(r"[a-z]", said, re.I) or text[:found.start()].rstrip(" *").endswith("€")
                or MONEY_AFTER.match(text, found.end())):
            continue
        (want,) = figures(said)
        slack = want * 0.01 if re.search(r"[a-z]", said, re.I) else 1
        if not any(abs(got - want) <= slack for got in have):
            missing.append(said)
    return missing


def pages(db):
    """{(volume url, pdf page): authority} of every extracted table's pages."""
    found = {}
    with contextlib.closing(sqlite3.connect(db)) as con:
        url = dict(con.execute("SELECT file, url FROM fonte"))
        for table, key in con.execute("SELECT DISTINCT sql_table, table_key FROM column_def"):
            for file, first, last in con.execute(
                    f'SELECT source_file, min(pdf_page), max(pdf_page) FROM "{table}" GROUP BY 1'):
                for page in range(first, last + 1):
                    found[url[file], page] = key.split("/")[0]
    return found


def mixed_tables(answer, db):
    """The authorities of each markdown table column that links to pages of more than one.
    Amounts of different sources one under the other look like they add up; side by side,
    a column each, is a comparison and is fine. Told by the page links; a cell citing
    several sources is a reference and does not count."""
    of, mixed = pages(db), []
    for block in re.findall(r"(?:^[ \t]*\|.*(?:\n|$))+", answer, flags=re.M):
        columns = {}
        for line in block.splitlines():
            for i, cell in enumerate(re.split(r"(?<!\\)\|", line.strip())):
                cited = {of.get((url, int(page)))
                         for url, page in re.findall(r"(https://[^\s)#]+\.pdf)#page=(\d+)", cell)} - {None}
                if len(cited) == 1:
                    columns.setdefault(i, set()).update(cited)
        mixed += [sorted(c) for c in columns.values() if len(c) > 1]
    return mixed


def score(question, answer):
    if not answer.strip():
        return "errore"
    want = [v for v in question["atteso"].split("; ") if v]
    if want and all(states(answer, v) for v in want):
        return "ok"
    return "SBAGLIATA" if question["tipo"] == "valore" else "leggi"


def ask(question, config, cwd, model):
    cmd = ["claude", "-p", question["domanda"], "--mcp-config", str(config),
           "--strict-mcp-config", "--tools", "", "--allowedTools", TOOLS,
           "--setting-sources", "", "--output-format", "stream-json", "--verbose"]
    if model:
        cmd += ["--model", model]
    try:
        done = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=TIMEOUT)
        events = [json.loads(line) for line in done.stdout.splitlines() if line.strip()]
        info = next(e for e in events if e.get("type") == "result")
    except (subprocess.TimeoutExpired, json.JSONDecodeError, StopIteration) as e:
        return "", [], 0, type(e).__name__
    text = info.get("result") or ""
    if info.get("is_error"):
        return "", [], 0, text
    return text, tool_results(events), info.get("total_cost_usd", 0), ""


def tool_results(events):
    """The text of each tool result in the run."""
    found = []
    for event in events:
        content = (event.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else []:
            if block.get("type") != "tool_result":
                continue
            inner = block.get("content")
            if isinstance(inner, str):
                found.append(inner)
            else:
                found += [x["text"] for x in inner or [] if x.get("type") == "text"]
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("year")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--only", action="append", default=[], help="question id")
    parser.add_argument("--model", default="")
    parser.add_argument("--db", default=str(ROOT / "site" / "armtrace.sqlite"))
    args = parser.parse_args()
    db = Path(args.db).resolve()
    if not db.exists():
        sys.exit(f"{db}: missing; run python3 tools/build_site.py")
    asked = [q for q in questions(args.year) if not args.only or q["id"] in args.only]
    if not asked:
        sys.exit("no such question")

    out = layout.work_year(args.year, ROOT) / "eval-questions"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    results = []
    with tempfile.TemporaryDirectory(prefix="armtrace-questions-") as work:
        config = Path(work) / "mcp.json"
        config.write_text(json.dumps({"mcpServers": {"armtrace": {
            "command": sys.executable,
            "args": [str(ROOT / "mcp_server" / "armtrace_mcp.py"), str(db)]}}}))
        with ThreadPoolExecutor(args.jobs) as pool:
            answers = pool.map(lambda q: ask(q, config, work, args.model), asked)
            for q, (answer, results_seen, cost, error) in zip(asked, answers):
                missing = unsupported(answer, results_seen)
                row = {"id": q["id"], "tipo": q["tipo"], "esito": verdict(q, answer, missing),
                       "sql": "si" if re.search(r"\bselect\b", answer, re.I) else "no",
                       "fonte": "si" if "documenti.camera.it" in answer else "no",
                       "costo": round(cost, 3), "importi_non_trovati": "; ".join(missing),
                       "tabelle_miste": "; ".join("+".join(t) for t in mixed_tables(answer, db))}
                results.append(row)
                (out / f"{q['id']}.md").write_text(
                    f"# {q['domanda']}\n\nAtteso: {q['atteso']}\nNota: {q['nota']}\n\n"
                    f"{answer or error}\n"
                    + (f"\nImporti in nessun risultato: {'; '.join(missing)}\n" if missing else ""),
                    encoding="utf-8")
                print(f"  {row['esito']:<9} {row['id']:<26} sql {row['sql']}, fonte {row['fonte']}"
                      f"  {error}"
                      + (f"  importi non trovati: {row['importi_non_trovati']}" if missing else ""),
                      flush=True)
    with open(out / "results.tsv", "w", encoding="utf-8", newline="") as f:
        f.write(f"# model {args.model or 'default'}\n")
        writer = csv.DictWriter(f, fieldnames=list(results[0]), delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(results)
    n = {k: sum(r["esito"] == k for r in results) for k in ("ok", "SBAGLIATA", "leggi", "errore")}
    print(f"{n['ok']} ok, {n['SBAGLIATA']} sbagliate, {n['leggi']} da leggere, {n['errore']} errori "
          f"su {len(results)}; SQL mostrato in {sum(r['sql'] == 'si' for r in results)}, fonte in "
          f"{sum(r['fonte'] == 'si' for r in results)}; ${sum(r['costo'] for r in results):.2f} "
          f"-> {out / 'results.tsv'}")
    print(f"risposte con importi che nessuna query ha dato: "
          f"{sum(bool(r['importi_non_trovati']) for r in results)}; con tabelle che mescolano le "
          f"fonti: {sum(bool(r['tabelle_miste']) for r in results)}")
    return 1 if n["SBAGLIATA"] or n["errore"] else 0


if __name__ == "__main__":
    sys.exit(main())
