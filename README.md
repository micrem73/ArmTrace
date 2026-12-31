# ArmTrace

> **Disclaimer.** These answers come from automated processing, so they can contain errors,
> including significant ones. Always check them against the official reports; no liability is
> accepted for any use of this information.

Italy's yearly reports on arms exports (Law 185/1990) as a database anyone can query:
every table of the official PDFs as rows, each row linked to the page it comes from.

**Explore it: https://micrem73.github.io/ArmTrace/** — browse the tables, or ask your own
questions in SQL (the SQL tab has ready-made ones). Everything runs in your browser.

## What is in it

- **2025**: all 156 tables of the report, 151 imported as rows (the other 5 are charts, not listed in the explorer),
  checked against their printed totals.
- **2021–2024**: every table found and cut into its own PDF; not yet imported as rows.
- The register of companies (Difesa, Annesso 2) for 1995–2025 is being rebuilt on the
  branch `RNI_build`.

## Use the repo

```bash
pip install --user -r requirements.txt
bash In/download_185.sh In In/manifest.tsv     # the official reports, into In/<year>/

python3 run_year.py 2025                       # find and cut every table  -> Out/2025/
python3 ExtractTables.py 2025                  # tables as rows -> Out/2025/armtrace-2025.sqlite
python3 tools/build_site.py                    # the explorer  -> site/
python3 -m http.server -d site 8000            # try it at http://localhost:8000

make check                                     # lint and tests
```

### Ask Claude (local, draft)

`mcp_server/` lets Claude query the database, read-only: every answer comes with its SQL, the
page of the official report and warnings about sums that go wrong. After `build_site.py`, once,
from the repo's folder:

```bash
claude mcp add --scope user armtrace -- python3 "$PWD/mcp_server/armtrace_mcp.py"
```

Then ask in any Claude Code session, in Italian or another language. For example:

- *Quale paese ha ricevuto il valore più alto di licenze di esportazione nel 2025, e quanto?*
  (which country got the highest value of export licences, and how much?)
- *Per RWM Italia nel 2025: quanto è stato autorizzato, quanto esportato e quanto pagato?*
  (RWM Italia: how much was licensed, exported and paid?)
- *Quanto è stato esportato in Kenya nel 2025 secondo le Dogane?*
  (how much went to Kenya according to Customs?)
- *Quale banca ha segnalato gli importi più alti sulle esportazioni nel 2025?*
  (which bank reported the largest amounts on exports?)

How often it answers correctly: `make eval-questions`.

The database is also in the repo: `Out/2025/armtrace-2025.sqlite` (and `.sql`).
Example questions are in `queries/2025.sql`.

## Where things are

| | |
|---|---|
| `In/` | the official reports (downloaded, not in git) and their manifest |
| `Out/<year>/` | what the pipeline makes: table PDFs, the database, review pages |
| `lib/`, `editions/` | the reading code; one file per edition for what differs |
| `tools/`, `tests/` | helpers, the explorer build, the test suite |
| `web/` | the explorer |
| `mcp_server/` | the MCP server, and what each table means (`descrizioni.tsv`) |
| `queries/` | example questions, shown in the explorer |

## More

- [DECISIONS.md](DECISIONS.md): what was decided and why.
- [CLAUDE.md](CLAUDE.md): working notes and the full list of commands.
