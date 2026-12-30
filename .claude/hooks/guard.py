#!/usr/bin/env python3
"""Claude Code hooks for the rules that must hold without exception.

    guard.py pre    PreToolUse on Edit/Write: the sources in In/ are never edited,
                    and Out/ is never hand-edited (only Out/.work/, where checkers
                    write their verdicts). Before an edit of an expected value
                    (tests/golden/, tests/evals/), ask the person.
    guard.py post   PostToolUse on Edit/Write: lint the edited .py file (ruff.toml).
    guard.py stop   Stop: if mcp_server/ or its test has uncommitted changes, however
                    made, lint them and run the server's tests. If the answer has a table
                    column linking report pages of two authorities (MAE, DOG, MEF), send
                    it back.

Exit 2 blocks the tool call (pre) or hands the message back to Claude (post).
Writes through Bash are not seen here; the scripts that own In/ and Out/ use Bash.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent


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


def stop(event):
    if event.get("stop_hook_active"):  # already sent back once: do not loop
        return 0
    return tables_apart(event) or server_checks()


def server_checks():
    watched = ["mcp_server", "tests/test_mcp.py"]
    changed = subprocess.run(["git", "status", "--porcelain", "--", *watched],
                             cwd=ROOT, capture_output=True, text=True)
    if not changed.stdout.strip():
        return 0
    for cmd in (["-m", "ruff", "check", "--quiet", *watched], ["-m", "pytest", "-q", "tests/test_mcp.py"]):
        result = subprocess.run([sys.executable, *cmd], cwd=ROOT, capture_output=True, text=True)
        if "No module named" in result.stderr:
            continue
        if result.returncode:
            print(f"mcp_server/ changed and {cmd[1]} fails:\n" + (result.stdout + result.stderr)[-3000:],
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
