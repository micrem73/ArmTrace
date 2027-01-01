#!/usr/bin/env python3
"""Claude Code hooks for the rules that must hold without exception.

    guard.py pre    PreToolUse on Edit/Write: the sources in In/ are never edited,
                    and Out/ is never hand-edited (only Out/.work/, where checkers
                    write their verdicts). Before an edit of an expected value
                    (tests/golden/, tests/evals/), ask the person.
    guard.py post   PostToolUse on Edit/Write: lint the edited .py file (ruff.toml).
    guard.py stop   Stop: if mcp_server/ or its test has uncommitted changes, however
                    made, lint them and run the server's tests. If the answer has a table
                    column linking report pages of two authorities (MAE, DOG, MEF), or states
                    an amount that no query of the armtrace server returned, send it back; the
                    amounts again up to SEND_BACKS times, then warn the person. Once the
                    licence analysis has run, an answer putting a company in a deduced
                    country without a degree is sent back. Changes to the analysis or its
                    test are linted and tested as the server's are.

Exit 2 blocks the tool call (pre) or hands the message back to Claude (post).
Writes through Bash are not seen here; the scripts that own In/ and Out/ use Bash.
"""
import csv
import json
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
NOT_COMPUTED = "Importi che nessuna query ha restituito: "
SEND_BACKS = 3  # times an answer goes back for such amounts, before the person is told instead
ANALYSIS_RUN = re.compile(r"python3? +\S*licence_countries\.py((?: +\d{4}\b)+)")
DEGREE = re.compile(r"\b(fort[ei]|probabil|debol|non determinat)")
# words of a company's name that do not tell it from the others
GENERIC = {"italia", "italy", "italiana", "fabbrica", "industrie", "industries", "systems", "sistemi",
           "aviation", "defence", "group", "societa", "officine", "meccaniche", "lavorazioni"}


def target(event):
    tool_input = event.get("tool_input", {})
    path = tool_input.get("file_path") or tool_input.get("notebook_path")
    return Path(path).resolve() if path else None


def ask(reason):
    """Let the person decide: the call runs only if they allow it."""
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "ask",
        "permissionDecisionReason": reason}}))
    return 0


def pre(path):
    try:
        rel = path.relative_to(ROOT)
    except ValueError:
        return 0
    parts = rel.parts
    if parts[:2] in (("tests", "golden"), ("tests", "evals")):
        return ask(f"{rel} holds expected values: check the report page before changing one, "
                   "never to make a test pass.")
    if parts[:1] == ("In",) and len(parts) > 2:
        reason = ("In/<year>/ holds the official reports, never edited. "
                  "Re-download them instead: skill download-sources.")
    elif parts[:1] == ("Out",) and parts[1:2] != (".work",):
        reason = ("Out/ is generated and never hand-edited. Change the code "
                  "and re-run (run_year.py, tools/build_index.py).")
    else:
        return 0
    print(f"blocked: {rel}: {reason}", file=sys.stderr)
    return 2


def post(path):
    if path.suffix != ".py" or not path.exists():
        return 0
    try:
        result = subprocess.run(
            [sys.executable, "-m", "ruff", "check", "--quiet", str(path)],
            cwd=ROOT, capture_output=True, text=True)
    except OSError:
        return 0
    if "No module named ruff" in result.stderr:
        return 0
    if result.returncode:
        print(result.stdout + result.stderr, file=sys.stderr)
        return 2
    return 0


def answer(event):
    """The text Claude is ending the turn with."""
    if event.get("last_assistant_message"):
        return event["last_assistant_message"]
    try:
        lines = Path(event["transcript_path"]).read_text(encoding="utf-8").splitlines()
    except (KeyError, OSError):
        return ""
    for line in reversed(lines):
        entry = json.loads(line)
        if entry.get("type") == "assistant":
            content = entry["message"].get("content")
            text = "".join(b["text"] for b in content if b.get("type") == "text")
            if text:
                return text
    return ""


def tables_apart(event):
    db = ROOT / "site" / "armtrace.sqlite"
    text = answer(event)
    if "documenti.camera.it" not in text or not db.exists():
        return 0
    sys.path.insert(0, str(ROOT))
    from tools.eval_questions import mixed_tables
    mixed = mixed_tables(text, db)
    if mixed:
        print("Una colonna mette insieme importi di fonti diverse (" + "; ".join("+".join(t) for t in mixed)
              + "). Affiancale in colonne distinte, con la fonte nell'intestazione, oppure fai "
              "tabelle distinte.", file=sys.stderr)
        return 2
    return 0


def computed_by_queries(event):
    """Sends back an answer on the reports that states an amount no query of the
    conversation returned: invented, or summed by Claude itself."""
    text = answer(event)
    try:
        lines = Path(event["transcript_path"]).read_text(encoding="utf-8").splitlines()
    except (KeyError, OSError):
        return 0
    entries = [json.loads(line) for line in lines]
    asked, said, sent_back = set(), [], 0
    for entry in entries:
        content = (entry.get("message") or {}).get("content")
        blocks = content if isinstance(content, list) else []
        asked |= {b["id"] for b in blocks
                  if b.get("type") == "tool_use" and b["name"].startswith("mcp__armtrace__")}
        if entry.get("type") != "user":
            continue
        if entry.get("isMeta"):  # this hook's own words among them
            sent_back += NOT_COMPUTED in str(content)
            continue
        typed = [content] if isinstance(content, str) else [
            b["text"] for b in blocks if b.get("type") == "text"]
        if typed:  # what the person wrote: a new question, a new count
            said, sent_back = said + typed, 0
    # Once sent back, taking the link off does not get the figure through.
    if not asked or not (sent_back or "documenti.camera.it" in text):
        return 0
    sys.path.insert(0, str(ROOT))
    from tools.eval_questions import tool_results, unsupported
    results = []
    for entry in entries:
        content = (entry.get("message") or {}).get("content")
        if isinstance(content, list):
            mine = [b for b in content if b.get("tool_use_id") in asked]
            results += tool_results([{"message": {"content": mine}}])
    try:
        results = [whole(r) for r in results]
    except (OSError, ValueError):
        return 0  # a saved result that cannot be read back: no ground to say anything
    missing = unsupported(text, results + said)
    if not missing:
        return 0
    found = NOT_COMPUTED + "; ".join(missing)
    if sent_back >= SEND_BACKS:
        print(json.dumps({"systemMessage": f"ATTENZIONE, non fidarti di queste cifre. {found}."}))
        return 0
    print(f"{found}. Ricavali con `interroga` (somme e differenze le fa SQL) oppure toglili.",
          file=sys.stderr)
    return 2


def whole(result):
    """A tool result too long for the transcript, read from the file it was saved to."""
    saved = re.search(r"saved to:? (/\S+?\.(?:txt|json))", result)
    if not saved:
        return result
    text = Path(saved[1]).read_text(encoding="utf-8")
    loaded = json.loads(text)
    if isinstance(loaded, list):
        return json.dumps([json.loads(block["text"]) for block in loaded])
    return text


def plain(text):
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return " ".join(text.lower().split())


def named(text, phrase):
    return re.search(rf"\b{re.escape(phrase)}\b", text) is not None


def degree_said(event):
    """Sends back an answer that puts a company in a country the licence analysis deduced
    without saying how surely: no report table prints it."""
    try:
        lines = Path(event["transcript_path"]).read_text(encoding="utf-8").splitlines()
    except (KeyError, OSError):
        return 0
    years = set()
    for line in lines:
        content = (json.loads(line).get("message") or {}).get("content")
        for b in content if isinstance(content, list) else []:
            if b.get("type") == "tool_use" and b.get("name") == "Bash":
                for found in ANALYSIS_RUN.findall(b["input"].get("command", "")):
                    years |= set(found.split())
    text = plain(answer(event))
    if not years or DEGREE.search(text):
        return 0
    for year in sorted(years):
        path = ROOT / "Out" / year / "autorizzazioni-paese.tsv"
        if not path.exists():
            continue
        with open(path, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                if not row["paese"]:
                    continue
                country = re.sub(r"^repubblica (di |del )?(?=serbia|montenegro)| d'america$", "",
                                 plain(row["paese"]))
                words = set(re.findall(r"[a-z]{5,}", plain(row["operatore"]))) - GENERIC
                if named(text, country) and any(named(text, w) for w in words):
                    print(f"{row['operatore']} in {row['paese']} è una deduzione, non un dato stampato: "
                          "di' il grado (forte, probabile, debole, non determinato) e la prova.",
                          file=sys.stderr)
                    return 2
    return 0


def stop(event):
    if event.get("stop_hook_active"):  # already sent back: only the amounts are asked again
        return computed_by_queries(event)
    return tables_apart(event) or degree_said(event) or computed_by_queries(event) \
        or server_checks() or licence_checks()


def server_checks():
    return checks("mcp_server/", ["mcp_server", "tests/test_mcp.py"], "tests/test_mcp.py")


def licence_checks():
    test = "tests/test_licence_countries.py"
    return checks("the licence analysis", ["tools/licence_countries.py", test], test)


def checks(what, watched, test):
    """Lint and test `what` if any of its files has uncommitted changes, however made."""
    changed = subprocess.run(["git", "status", "--porcelain", "--", *watched],
                             cwd=ROOT, capture_output=True, text=True)
    if not changed.stdout.strip():
        return 0
    for cmd in (["-m", "ruff", "check", "--quiet", *watched], ["-m", "pytest", "-q", test]):
        result = subprocess.run([sys.executable, *cmd], cwd=ROOT, capture_output=True, text=True)
        if "No module named" in result.stderr:
            continue
        if result.returncode:
            print(f"{what} changed and {cmd[1]} fails:\n" + (result.stdout + result.stderr)[-3000:],
                  file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    event = json.load(sys.stdin)
    if sys.argv[1] == "stop":
        sys.exit(stop(event))
    path = target(event)
    if path is None:
        sys.exit(0)
    sys.exit({"pre": pre, "post": post}[sys.argv[1]](path))
