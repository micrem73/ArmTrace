# Handoff: score the ArmTrace MCP server

Written 2026-12-30 for a Claude Code session on Michele's Linux machine, in the ArmTrace
folder (probably `/home/mic/ArmTrace`).

## Goal

Run 30 test questions through the new MCP server and find out how often Claude answers
correctly. Then go through the wrong answers with Michele. No model has been scored yet.

## Where things stand

- Work on branch `mcp`. It is the code of pull request
  https://github.com/micrem73/ArmTrace/pull/1 (branch `claude/project-thread-zh6xu8`, commit
  `bfcd9ae`, open, not merged) plus this file, which is not meant for `main`.
- Michele asked for a version for local use first. A public address waits for the scores.
- The server's own tests and lint pass. 127 existing tests did not run where the server was
  built, because they read the report PDFs, which were not there. Every one stopped on
  "sources for <year>: missing".
- `tools/eval_questions.py` has only been tried with a stand-in for `claude`, never with the
  real one. If it misbehaves, suspect the script before the answers.

## What was built

| File | What it is |
|---|---|
| `mcp_server/armtrace_mcp.py` | The server: `cerca`, `descrivi`, `interroga` (one read-only SELECT) |
| `mcp_server/descrizioni.tsv` | What 22 tables mean. Draft, not checked on the report's pages |
| `tests/evals/questions-2025.tsv` | 30 questions with known answers. Draft |
| `tools/eval_questions.py` | Asks Claude each question with only the server's tools, and scores it |
| `tests/test_mcp.py` | Tests of refusals, warnings and sources |

`CLAUDE.md` (section "MCP server") and `DECISIONS.md` (2026-12-30) have the rules and reasons.

## Steps

1. Look before switching branch: `git status`. If there are unsaved changes, show them to
   Michele and ask. Do not stash or discard them.
2. Get the branch and what it needs:
   ```bash
   git fetch origin
   git switch mcp
   git pull --ff-only
   pip install --user -r requirements.txt
   python3 tools/build_site.py
   python3 -m pytest -q tests/test_mcp.py
   ```
3. Try one question: `python3 tools/eval_questions.py 2025 --only totale-autorizzato`.
   A sign-in error means `claude` needs `/login` first.
4. Run all 30: `make eval-questions`. This uses Michele's Claude plan. Michele has agreed to
   this run; ask before repeating the full set. To retry one question, use `--only ID`.
5. Run `make check`. If a test says the sources are missing, the PDFs need downloading (skill
   `download-sources`). That is not a fault in this branch.

## Reading the results

Everything is in `Out/.work/2025/eval-questions/`: `results.tsv`, and one `.md` per question
with the expected values and the full answer. Each run replaces the last one, so copy the
folder first if you want to compare.

| Result | Meaning |
|---|---|
| `ok` | The answer states every expected value (figures to 1 %, small counts exactly) |
| `SBAGLIATA` | An expected value is missing. Read the answer: the scorer may have misread it |
| `leggi` | An ambiguous or unanswerable question. A person has to judge it |
| `errore` | No answer came back |

For each `SBAGLIATA`, find which of these is at fault: the description, the server, the
question or its expected value, or the scorer. Read a few `ok` answers too, since a right
number can come with a wrong explanation. Also note how many answers showed their SQL and a
link to the report.

## Traps in the 2025 data

- **Total authorised:** `sum(euro)` on `mae_a1` gives EUR 385 million. The right total is
  EUR 7.72 billion. The correct rule is stored in `column_def.sum_sql`.
- **Country in `mef_ii`:** it is printed only on the first row of each authorisation. For
  Israel, a plain filter gives EUR 6.3 million instead of 13.5 million. Join through
  `riga_autorizzazione`.
- **Causale in `mef_ii` and `mef_gg`:** adding up every causale mixes transactions with fees and
  penalties. For Israel, transactions alone are EUR 13.3 million.
- **Country names:** they differ between ministries (KENYA and Kenia, IRAQ and Irak). There is
  no shared country id yet.
- **Three measures:** authorised (MAE), exported (Dogane) and paid (MEF) must never be added
  together.

## Limits

- Do not change an expected value just to make a question pass. Check the report page first,
  then ask Michele.
- `descrizioni.tsv` and the questions are Michele's to correct. Propose changes, with the
  report page that supports them.
- Fix a server defect test-first, in `tests/test_mcp.py`.
- Commit fixes to `mcp`, each apart from this file, and pull before pushing. The Claude session
  in the project thread carries them into the pull request. Do not merge or publish: that is Michele's decision.

## Still open

- The acceptable error rate. Michele sets it; do not propose a pass mark as if it were agreed.
- Whether to offer the server at a public address.
- Whether to log people's questions. Nothing is logged today.
- A shared country id across tables.
- Datasette: its own MCP plugin returned both wrong totals above with no warning. The advice was
  to keep this server, and add Datasette only if people without Claude need to ask questions on
  a website. Michele has not decided.

## Report back

Give Michele the final summary line, a table of the wrong answers with their causes, and the
`leggi` answers to judge. Michele can paste that into the project thread.
