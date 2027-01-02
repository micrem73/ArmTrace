# 2022 import: where to start next session (2027-01-02)

Delete this file once the four decisions below are taken and applied. The reasons for the
import itself are in `DECISIONS.md` (2027-01-02).

## State

- 2022 is imported into `Out/2022/armtrace-2022.sqlite` / `.sql` (sha256 `36528e4908fe…`),
  from the split already verified. Branch `2022`, not merged into `main`, not published.
- 162 tables: 157 in SQL (152 PASS, 5 FAIL as print discrepancies), 5 charts not imported
  (`DIFESA/A2C6/3C`, `MEF/GF`, `MEF/NN`, `MEF/OO`, `MEF/PP`).
- `check_result`: 2660 PASS, 97 ROUNDING, 123 UNCHECKED, 19 FAIL (15 sums of the 5 tables,
  4 cross-table: A2 against A1 and DOG M1 against M, companies with no id).
- `make check`: 410 passed, 11 skipped (why was not looked at). Run before the last change, one
  line in `company-names.tsv`; after it only the 2022 tests and lint were re-run.
- `make regress` was not run (maintainer's rule). New reading rules are switches in `RULES` of
  `editions/y2022.py`; their code and a few hooks are in `lib/`.
- `make eval-licences` FAILS with 2022 in the database (decision 2).

## Decisions open (maintainer)

### 1. Tables that do not add up as printed

Record them in `lib/data/known.tsv` as PRINT? Rows were read as printed.

| Table | Page | Print |
|---|---|---|
| MAE/T4 | p29 | 84 destination countries for 2022, its bands add up to 87 |
| MAE/T10 | p45 | 2019-2021 totals larger than the printed rows (perhaps countries with no 2022 entry are left out) |
| MAE/T12 | p47 | Numero parti 2022 total 368.433.463, rows give 368.433.464 |
| MAE/T13 | p50 | the same one unit; 2019 and 2020 totals larger than their rows |
| MAE/T142 | p53 | 2019 share 92,7, the fifteen rows give 92,67 |

### 2. B7 + B6 against A2 and B1

B7 prints 3.545.443.011,97 (p582), B6 285.268.970,67 (p561): together 65.000,00 more than the
3.830.646.982,64 of A2 (p487) and B1 (p546). Each table adds up to its own total.
`tools/licence_countries.py` (`check_totals`) stops on it for every year, so the licence tool
and `make eval-licences` do not run while 2022 is in `site/armtrace.sqlite`.
Suggested: accept it as a listed print error, with a warning.

Counts measured with nothing saved:

| Licence cases | 2022 left out | gap ignored |
|---|---|---|
| concorde | 0 | 1 |
| discorde (doubtful case) | 1 | 1 |
| not found | 1 | 2 |
| not determined | 2 | 3 |
| year not imported | 8 | 5 |
| numbers given to the wrong licence | 0 | 0 |
| payments found | 16 of 17 | 19 of 22 |

Payments not found with the gap ignored: 2022 69855 3.040,00 and 75563 1.079.136,00 (the
database reads 3.040,02 and 1.079.136,69: the hand reconstruction dropped the cents), and
2023 69855 63.800,00 (not looked into; also missing with 2022 left out).

### 3. Company names with no id

`python3 tools/companies.py 2022` lists the clusters; answer with `--same` / `--apart`, then
`tools/import_queue.py 2022 --extract`, re-judge `recheck`, `ExtractTables.py 2022 --merge`.
Compared by spelling, tables and years only.

| Printed in 2022 | Also printed | Suggested |
|---|---|---|
| AEROSEKUR (Difesa 4) | AERO SEKUR SPA [6] | same |
| AEROSPACE TECHNICAL CONSTRUCTION (DOG M) | …SYSTEM S.R.L. - IN SIGLA (DOG M1) | same |
| AGS - ITALY AIRCRAFT GROUD EQUIPMENT SRL (Difesa 4) | AGS ITALY [302] | same |
| E.M.T.B. S.r.l. (MAE A1) | E.M.T.B. ENGINEERING MACHINERY TOOLING BOLZANO S.r.l. [457], 2023 | same |
| ESPLODENTI SABINO S.R.L. (DOG O) | ESPLODENTI SABINO S.p.A. [222], register 00126 | same |
| FUCINE UMBRE (Difesa 4) | Fucine Umbre Srl [59] | same |
| I.F.E.N. IMPIANTI FORNITURE ELETTRICHE NAVALI - (MAE E) | …- ING. AMEDEO LIA S.P.A. [173] | same |
| INVERNIZZI PRESSE DI INVERNIZZI MAGGI LAURA & C. (s.n.c.) | INVERNIZZI PRESSE S.r.l. [174], 2023-2025 | same firm, new legal form |
| IVECO - OTO MELARA SCRL (DOG M) | IVECO S.P.A. [423], OTO MELARA [514] | the consortium [175], neither of these |
| M.E.S. MECCANICA PER L'ELETTRONICA E SERVOMECCAN (MAE E) | M.E.S. S.P.A. [178] | same |
| MOOG ITALIANA (Difesa 4) | MOOG ITALIANA S.R.L. [103] | same |
| NIDEC FIR INTERNATIONAL S.r.l. (A5/2, register 00887) | NIDEC FIR S.r.l. [497], register 00505 | apart (register rule); a list name makes no company by itself, so it needs its own row |
| PIAGGIO AEROSPACE (Difesa 4) | BAYKAR PIAGGIO AEROSPACE SPA [21], 2025 | same, renamed (probable) |
| PIETRO ROSA TBM (Difesa 4) | PIETRO ROSA TBM S.r.l. [123]; ROSA S.p.A. [426] | merge with [123]; ROSA stays apart (MAE E 2022 prints both) |
| POGGIPOLINI S.R.L. (DOG M) | POGGIPOLINI S.p.A. [124] | same |
| SIRIO PANEL S.P.A. (DOG M) | SIRIO PANEL [333] | same |
| TELCO S.r.l. (A5/2, register 00877) | TELCO [358] | same |
| VITROCISET S.p.A. (A5/2, register 00557) | VITROCISET [340] | same |
| LAVORAZIONE MECCANICA PER AERONAUTICA SRL | none | new company |
| MECCANICA PIGATO TORINO | none | new company |
| S3LOG | none | new company |

### 4. Register numbers

SIGMA CONSULTING S.r.l. [561] is printed in 2022 under 00785 and 00878: one company
registered again, or two? (The other register warnings are from other years.)

## Also

- Remind the maintainer: the first licence numbers saved for 2024 and 2025 are not recomputed
  now that 2022 is there; delete their rows in `lib/data/licence-numbers.tsv` to redo them.
- `CONGO` (licence 61282) with no country id appears in 2022 too: EE1 p168, GG1 p333, II1 p504.
- `Out/.work` is not in git: on a fresh checkout get the sources (`download-sources`), then
  `tools/import_queue.py 2022 --extract` restores the verdicts.
- Next year to import: 2021.
