# Decisions

One line of decision, one line of reason. Newest last.

## 2026-10-16 — switch to Claude, CLAUDE.md is the contract

- **Language: Python 3.10; PDF libraries pypdf (split, verify) and pymupdf (catalog, page rendering).**
  Already in use; changing them would invalidate the 2025 verification for no gain.
- **Database: SQLite** (`Out/CATALOG/catalog.sqlite` already exists), with a plain `.sql` dump as the deliverable.
  Zero-server, one file, reproducible; the dump keeps the result engine-neutral.
- **Sources live in `In/<year>/`, downloaded fresh from the URLs in the manifest, never edited.**
  The old `reports_185_1990/2024/` copies had been re-saved by macOS Preview (2026-01-28,
  "Quartz PDFContext, AppendMode"), so they were no longer the official files.
- **One shared engine plus a small per-edition module, not one full script per year.**
  The per-year forks (1.7k–2.3k lines each) existed to stop a shared change from breaking a
  verified year; a golden regression test per verified year does that without the copies.
- **Output path: `Out/PDF/<authority>/[<lawcode>/]<TableCode><Year>V<StartVolume>P<StartPrintedPage>.PDF`.**
  The start volume and printed page make a table findable in the source without opening the manifest.
- **Validation by Claude Code subagents reading rendered page images; no LLM call inside the pipeline.**
  Images can be read on pages whose text layer is garbled (~498 pages in 2025), which text checks cannot.
  Python stays deterministic and reproducible.
- **AGENTS.md is retired; its traps live as comments beside the code they protect, and as tests.**
  Each trap is a bug that shipped; a test keeps it fixed, prose does not. A separate trap list drifts.
- **OCR is out of scope.** Pages with no usable text are the ceiling, not a defect.
  Narrowed 2026-10-17: glyph recovery (below) is not OCR and is in scope.
- **Table list is built once per year; subagents cut and check one table each; one agent fixes the code.**
  Boundaries depend on the whole volume (listings, joins, reprints), so a table cannot be cut in
  isolation; parallel code edits would collide. After a fix the list is rebuilt from cached page text
  and diffed, and only changed rows are re-cut and re-checked. 5 failed cycles → `HUMAN-REVIEW.md`.
  Years are not run in parallel.

## 2026-10-16 — filename carries code and printed page

- **The filename's `P` number is the page printed on the document, not the PDF index.**
  It is the number a reader finds in the paper report. Computed as PDF index + the volume's folio
  offset (`indice.folio_map`, the mode of folio − index; 2025: vol. I −4, vol. II +1038), stored as
  `folio_offset` in the manifest. A volume with no legible folio falls back to the PDF index, and
  the table list notes it.
- **The filename carries the table code, never its title.** Titles are not needed in the name or the list.

## 2026-10-16 — pilot of the check loop

- **A table's own cover sheet is not part of its file.** The Dogane open each table with a page
  naming it ("Riesportazione (RE) / TAB. M - APPENDICE") and no data; the file holds only the pages
  the table numbers, so its page count equals its `Pag. N di X` stamp. The cover goes to TRASH.
  Detected by `pageio.is_table_cover()` after detection (`drop_covers`), so `appendix_code()` still
  reads it. **Exception: the cover stays when it is the only page naming the table** — the Dogane
  summaries ("Riepilogo per operatore/paese", e.g. `M1`, `O2APPENDICE`) print no caption on their
  data pages, and a file must be identifiable from its own pages. 2025: 48 covers, 30 dropped, 18 kept.
- **Checker results distinguish `absent` from `unreadable`.** MEF, Difesa annexes and relation
  exhibits print no page stamp, and Dogane pages no ministry heading; a value the document does not
  print is not doubt about the cut. Only `unreadable` (printed but illegible) makes a verdict UNSURE.

## 2026-10-16 — full 2025 check, review round 1

- **A Difesa annex is filed under the article its own pages cite** (`pageio.cited_article`, step
  `difesa_articles`). 2025: Annesso 2 → `DIFESA/A5/2` (Registro Nazionale delle Imprese, art. 5),
  3A–3C → `A2C6`, Annesso 4 cites none → `DIFESA/4`, no article level rather than a guessed one.
  The old rule filed every annex under `A2C6`.
- **An exhibit cut off a shared page holds the exhibit only.** Its band starts 2 pt above its own
  heading (the 20 pt margin took the last row of 8.6 into 8.7), and a ruled exhibit ends at its last
  rule (Tabella 12 carried the paragraph introducing Tabella 13). Prose between exhibits belongs to
  neither.
- **Vol. I printed p. 1034 (the one-page "VALORE" summary before F1) stays untabled**, by review.

## 2026-10-17 — what the split PDFs keep, and where SQL comes from

- **SQL extraction reads the source volumes in `In/`, through `Out/tables-<year>.tsv`; the split PDFs
  are a review view only.** A split keeps each page's content and its embedded fonts, but drops what
  lives at document level: the tagged structure (2025 vol. I: 36 `Table` elements, 755 `TR`, 4712
  `TD`, the publisher's own cell grid), page labels, bookmarks and document metadata. The exhibit
  crops drop marked content too. Reading the sources loses none of it.
- **Printed page numbers come from the PDF's /PageLabels first**, the folio-offset guess second, the
  PDF index last. For 2025 the labels agree with the folio offset on all 150 tables.
  *Amended 2026-10-17:* a volume's labels are dropped when most of its numeric labels contradict
  the folio offset. 2024 vol. II restarts its labels at 1 while the paper continues vol. I's
  numbering (PDF p55: label 51, printed 1061), which named all 89 vol. II tables 1010 pages low.
- **A full run removes table PDFs it did not write** (`--only` keeps the rest), so `Out/<year>/PDF`
  does not depend on earlier runs: the 2024 rename above left 91 stale files beside the new ones.
- **The verifier matches a file to its index row and manifest span on authority and article, not
  the code alone**: 2024 MAE and Dogane both print N2, O1, P2. `identity.title` reads garbled MAE
  pages through `lib/glyphs`, compares words on 6 letters (2024 MAE prints "ESPORTAZIONI
  DEFINITIVE" for "Esportazione definitiva"), and when a page prints no title only the stamp
  `Pagina 1 di <pages> TAB <code>` is accepted, as SKIP, never PASS.
- **Every split PDF carries its provenance** in its document info: /Title = table key, /Subject =
  JSON with each source file, its SHA-256, PDF and printed page range, and the bookmark titles
  pointing into the table. No dates, so output stays byte-reproducible.
- **A note printed under a table's grid belongs to the table** (opens with `(*)`, `*`, `(1)`,
  `Fonte`, `Nota`, `N.B.`, within 14 pt). Prose after a table still does not.
- **Unattributed pages go into one trash PDF per volume**, `Out/TRASH/<year>/<volume>_TRASH.PDF`, with a
  bookmark per run and provenance in its metadata; `<volume>.tsv` maps each run (source pages,
  reason) to its pages in that file. 2025: vol. I 43 pages / 15 runs, vol. II 104 pages / 34 runs.
- **Every part of every source page lives in exactly one output**: a table file, a table's cut-out
  part, or the trash. The leftovers of cut exhibit pages (prose, charts, running header) go to the
  volume's trash file as `cut-leftover` rows. `tools/page_check.py <year>` proves it from what is on
  disk (provenance + trash index) and runs as the final step of every full extraction; a failure
  fails the run. 2025: 2096 pages, 29 of them split into cut parts.

## 2026-10-17 — output layout

- **`Out/<year>/` holds what people and the extractor use; `Out/.work/` everything else** (`lib/layout.py`).
  Per year: the table PDFs, one trash PDF per volume, `review.html` (the one page to open), and
  `tablesindex.sqlite` with `tablesindex.tsv` / `tablesindex-trash.tsv` (same rows as text, for grep,
  diff and tests). `tablesindex` replaces the table list, the checker summary, the trash TSVs and
  the verifier's HTML as things to read; its `segments` table is what the SQL extractor queries to
  find a table in the source volumes. `tagged_pages` counts source pages with a tagged Table.
- **`run_year.py <year>`** runs step 1, the verifier, the publish step and the page check, stopping
  at the first failure. The page check reads only what is published.
- The page cache keeps one entry per volume; superseded entries are deleted.

## 2026-10-17 — escalation by kind, not by count

- **Replaces "5 review cycles, then a person".** In 2025 every failure resolved in 1–2 rounds, and most
  were convention questions that only a decision settles; extra cycles would have meant either the
  agent deciding them or wasted rounds, and a high cycle count invites fitting the code to the
  checker (the T2 footnote loss was such a side effect). Now the checker gives each FAIL/UNSURE a
  kind: `convention` → the human at once; `code` → fixed, the human after 2 failed fixes; `checker`
  → a second independent checker, the human if they disagree. `tools/recheck.py` keeps per-table
  history, re-queues tables whose content changed, lists tables that changed after a PASS, and writes
  `Out/<year>/HUMAN-REVIEW.md`.

## 2026-10-17 — one "done" command, hooks behind the hard rules

- **`make check` is "done": ruff (correctness rules only, `ruff.toml`), then the full test suite.**
  One command that exits non-zero gives an agent the same verdict a person gets. Ruff is a single
  dev-only binary; style rules stay off so the lint never asks for churn.
- **The golden tests fail with "sources missing" when `In/<year>/` is absent or the wrong size.**
  Sources are not in git, so a fresh worktree has none; a bare subprocess error read like a regression.
- **`In/<year>/` and `Out/` (outside `Out/.work/`) are protected by a PreToolUse hook, not only by prose.**
  A rule that must hold without exception needs a block, not just a reminder. Bash writes are not
  covered: the scripts that own those trees use Bash.

## 2026-10-17 — one engine, one small file per edition

- **`lib/engine.py` is the step-1 engine for every year; `editions/y<year>.py` holds what one edition
  differs in (`VOLUME`, and its own version of a function only if `engine.OVERRIDES` lists it).**
  The per-year copies made each fix local to its year: the cover and Difesa-article rules of 2025
  review round 1 never reached 2024. The template and the 2024 copy are deleted; 2024 restarts as an
  edition file. One entry point: `python3 Reports2PDFTables.py <year>`. A trap test fails when an
  edition redefines an engine function that `OVERRIDES` does not list.
- **The table checker has its own eval: known-good and deliberately broken cuts, scored by `make eval`.**
  Its verdicts decide what each table needs next, and nothing tested them: a prompt edit or a new
  model could pass a short cut unseen. 2025 kept no FAIL verdicts, so the broken cases are made by
  mutating good cuts (a page dropped or added, wrong code, printed page, article, authority) in a
  throwaway copy of the repo, where step 1 is a stub so the checker judges the cut it is given.
  Costs tokens, so it is run on change, not in `make check`.

## 2026-10-17 — garbled pages: recover the glyphs, never guess

- **The garbled pages are a per-font substitution, not damage.** Their fonts carry no /Encoding
  and no /ToUnicode; codes run 1..N in the order of the original codes, glyphs are named `uniE000…`, so text
  extraction returns Private Use Area code points. The outlines are intact and the substitution is
  constant within a font object. Same signature in 2020, 2023, 2024 and 2025 vol. I and 2025
  vol. II, under four different final producers, so it comes from the MAE annex as supplied, not
  from the volume's assembly. 2025: 17 MAE tables wholly, 3 partly unreadable (497 pp); 2024
  vol. I: 335 pp, vol. II none.
- **Recover the text by identifying each glyph outline, not by reading the page image.**
- **Rule: no guess.** A glyph is decoded only when its identity is certain: its outline matches
  exactly one character of the reference font, and nothing else in the reference font has that
  outline. Anything else (`l`/`I`/`1`, `O`/`0`, a shape matching nothing) stays undecoded and is
  carried as such into SQL, flagged; no context, dictionary or statistics may resolve it. A wrong
  character is worse than a missing one. The glyph map is a versioned data file, so a run is
  reproducible and every decoded character traces to an outline and a match.
- **An empty `uniE000` is the space (decided 2026-10-17).** Shape cannot name a glyph with no
  outline. In 220 of the 288 garbled fonts `uniE000` is empty, has that face's space width (Times
  250, Arial 278, Courier 600, MS Sans Serif 278: 220 of 220) and the lowest code in the font's
  order (Mac Roman, which all 288 follow). The other 68 subsets have no space and an outline at
  `uniE000`, decoded by shape like any glyph. The one decode by width and order, not by shape.
- **Human review of the glyphs shape cannot settle (2026-10-17, page "Garbled Glyph Proofs").**
  Lookalikes: an outline Windows shares between a Latin letter and a Greek/Cyrillic/Armenian twin
  is the Latin letter, because these fonts' one-byte Mac Roman code space holds only that one;
  confirmed by a person on all 12 outlines (1,219 occurrences). Open glyphs named by a person
  from the rendered glyph and its line: 2023 `b`, `_`, `€`, `p` (×2); 2025 `b`, `m`. The 2025
  Times `uniE000` is the Windows `.notdef` box, identical point for point: no character, stored
  flagged, never mapped to one. The 2025 Times `uniE001` (empty, width 250, first after the box)
  is the space, accepted by the user on the space rule's evidence.
- **Built (2026-10-17).** `tools/build_glyphmap.py` writes `lib/data/glyphmap.tsv` (348
  distinct outlines: 319 by the archive, 315 of them confirmed by Windows, 10 by Windows
  alone, 19 by a person); `lib/glyphs.py` decodes with it. 2020, 2023–2025: 1,658,207
  garbled characters, all decoded but the three 2025 `.notdef` boxes; the 1,400 hand-classified
  occurrences agree. Two cases found while building: a font repaired by a later tool (2023
  vol. I, callas) whose CMap names every glyph but sends one hyphen to U+E000, decoded
  only where the CMap sends the code to the glyph's own name; and a Wingdings font
  (2020), whose PUA code points are its real symbols, left as printed. The Windows files
  are inputs to the builder only and are not committed.
- **Encoding errors printed in the source are kept as printed.** Six sequences (45 occurrences,
  2023–2025, MAE tables): `Â°`, and `Â€™ Â€“ Â„¢ Â€Œ Â€` from UTF-8 read as cp1252 and then
  upper-cased. A person confirmed each matches the page. The suggested reading is a hint only.

## 2026-10-17 — what was kept from ROADMAP.md and READING-TABLES.md (both retired)

Measurements and thresholds stay beside the code that uses them (`lib/geometry.py`,
`lib/grammar.py`, `CatalogueTables.py`); history is in git. What remains are decisions.

- **Order after step 1: catalog, then diff, then schema, then extractor with verification;
  the tool bake-off last.** A schema written before a second year is catalogued encodes one
  year's layout as the ontology; choosing a reader before ground truth exists picks it for its
  documentation.
- **Step 2 measures shapes before it extracts (`CatalogueTables.py`); tabula-based CSV export
  is deleted.** It could not rotate (48 tables of 2025 print rotated content), could not see
  one-point rules, and had no record grammar (MAE: group header, wrapped record, subtotal).
- **Rotation is per content block, never per page; never inferred from box aspect ratios.**
  One page carries a rotated table and an upright running banner.
- **Printed edges beat printed labels; the body is the witness when the drawing is
  incomplete.** Labels are left-aligned and values right-aligned, so labels misplace values.
- **A stacked header is one header; a column name is a path** (`Anno 2023 / Valore in €`),
  or two years' values land in one column.
- **Printed values are parsed to `Decimal`, Italian convention, or `None`; never `float()`.**
  `1.234,56` → 1234.56; `—` is NULL, never zero; `016` is a Military List category, an
  identity, not 16; `1,234.56` is refused. Dash versus zero is a column-level policy.
- **`unknown` is a real grammar, preferred to a fit**, recorded with a reason.
- **The tables print their own totals; they are the extraction's oracle.** Per additive
  column, the sum of the rows against the printed total, plus row counts against the index
  page counts and text coverage against the source page; FAIL at zero.
- **Schema (decided, not built): one lossless EAV `stg_cell`** (authority, article, code,
  year, page, row_ord, col_ord, row_kind, col_key, raw_text, num_value, text_value, unit,
  is_total) plus curated projections from a lineage map. `DECIMAL`, units in `column_def`,
  `snake_case` names with the printed Italian in `column_def.label_it`; deterministic output:
  fixed order, explicit columns, 2-dp decimals, LF, UTF-8 without BOM, `BEGIN`/`COMMIT` per
  file, `--replace` opt-in for `DROP`.
- **No coverage claim without the extractable fraction beside the total.**
- **Glyph recovery, as measured (2026-10-17); built in `lib/glyphs.py`.** The garbled fonts are
  Windows 10/11 TrueType (versions 6.90–7.01; Times New Roman regular and bold, Arial Bold,
  Courier New Bold, Microsoft Sans Serif) converted to Type 1 by a fixed formula: each
  quadratic segment P0–Q–P2 becomes the cubic c1 = Q, c2 = P2 + (Q − P2)/3, at 1000/2048
  scale, glyphs numbered in Mac Roman order. Every decoded glyph with a non-negative left
  side bearing is identical to Windows (10,989 of 10,989); glyphs reaching left of the origin
  are shifted in x by the converter (+1 or +4 units, Times `p` non-uniformly). Archive copies
  decode 99.3% of the 11,535 distinct garbled glyphs; Windows files and human review settle
  the rest (above). PyMuPDF truncates span font names to 24 characters: resolve fonts per
  page, not by name.

## 2026-10-18 — 2024 check round: two stamp shapes, by review

- **A clipped stamp total is read from the page numbers.** 2024 MEF prints `N / 13` on its
  132- and 135-page tables (EE, GG): the total is cut to two digits. `page_count` passes when
  the numbers run without a gap to the file's last page and that page closes the table
  (`Totale Complessivo`). The two checkers had disagreed on EE; the human decided.
- **A totals-only overflow page belongs to its table.** 2024 MEF HH prints `17 / 17` on p1443
  and again on p1444, which holds only the `Totale Complessivo` row: the file keeps it and has
  one page more than the stamp. Dropping it would lose the grand total.
- **The Dogane `TAB.` marker needs a word boundary.** "MALTA" beside "B.M.A." extracts as
  `MALTAB.M.A.` (2024 vol. II p465), which filed four MEF pages under DOG art. 1 comma 2 and
  split Tabella II: 1 page kept, 136 trashed.
- **The MEF relation's own exhibits are tables, filed `MEF/REL/<code>`.** The relation prints
  six exhibits before the annex (2024 vol. II p78-82, 2025 p263-267): the uncoded "Riepilogo
  saldi esportazioni ed importazioni" (code `SALDI`, the one code the document does not
  print), UE, LGP, IAA, FG, KK1. They were discarded as a "second print" and trashed, but only
  LGP and IAA copy their annex tables; FG, KK1, UE and two SALDI rows disagree with them (2024
  FG: €4,380,567,163.68 in the relation, €4,315,708,982.69 in the annex). Both are kept, never
  reconciled. `REL` sits in the lawcode slot so MEF/REL/UE and MEF/UE stay two tables. By
  review: extract all six; filing and the SALDI code were the reversible default, not asked.
- **Same-name notes go into `tablesindex.sqlite` (`tables.notes`), on both sides.** Each REL
  exhibit says "copy of MEF/X" (every amount found in the annex table, at least half of its
  amounts), "summary of MEF/X, matches" (a few amounts, all found there), or "differs from
  MEF/X" with both grand totals; each SALDI row is compared with its table's grand total.
  Grand totals are read by position on the cut files (pypdf scrambles the total row; rotated
  tables keep a row on one x), and two totals agree when one row holds the other (the
  relation prints only the grand total where the annex prints one per column). 2025: all six
  agree; 2024: FG, KK1, UE and SALDI rows AA and CC differ.
- **No table in the trash.** The page check reads every trash page and fails on one that
  prints a table marker (TAB. code, MEF caption, "Tabella N", "Pagina N di M") AND table
  content (3+ euro amounts or more lines than a cover). Dogane covers pass: marker, no content.
- **A totals row printed just under a grid belongs to the table** (`Totali`, within 24 pt of
  the last rule; 2024 p78).

## 2026-10-19 — 2023: three volumes, scanned Difesa annexes, bare exhibit titles

- **An edition may read every volume of its year** (`VOLUME = "all"`). 2023 is three
  volumes (MAE/Difesa/Interno, MEF, Dogane) whose folios run on; `both` reads only I and II.
- **Scanned pages are declared, not detected.** 2023 vol. I prints the Difesa section
  (p879-944) and the Interno page (p945) as images with no text layer. By review: the
  annexes are cut from a page map in `editions/y2023.py` (`declared_tables`, an engine
  override), read off the scans and filed as in 2025: Annesso 2 → `DIFESA/A5/2`, 3A-3C →
  `A2C6` (the scans print "art. 2 comma 6"), Annesso 4 → `DIFESA/4`. Their `source` is
  `declared`. A declared range overlapping a detected table stops the run. SQL extraction
  will need OCR for them. The Interno page is not a table (trash), as in 2025.
- **The Dogane cut-keyword cover is read by the engine** (`pageio.cover_code`, moved from
  `editions/y2024.py`): "Riepilogo per operatore TAB." / "M1" names M1-P1, whose data pages
  print no code. The same cover shape now classifies as Dogane (`ontology.DOG_CODE_RE`), so
  its article is kept (2023 vol. III p389 was filed `DOG/MAPPENDICE`).
- **Dogane pages do not vote on the code family.** A volume with no index is sampled for
  code shapes; the Dogane's M1-P2 made 2023 vol. III (Dogane only) family 2, whose style 3
  drops bare M, MG and MT. Dogane pages are now skipped in that sample.
- **A bare relation-exhibit title names its exhibit.** 2023 prints four MEF relation
  exhibits without `Tabella <code> -`; the code is the one 2024 and 2025 print before the
  same title (UE, LGP, IAA, FG). Annex pages, which repeat two titles, carry the running
  header "ELENCO TABELLE" and read no title. Reversible default, like `SALDI`.
- **The verifier reads what step 1 reads.** A page whose only text is the act's running
  header and folio is a scan (`pageio.no_text_layer`) and counts as unreadable, like a
  garbled one: the code check is a warning there, not a failure. The cut-keyword cover
  names its code to the verifier too, and an exhibit named by a title passes on its title,
  as SALDI already did.
- **The relation cutter knows the bare titles** (`emit.exhibit_headings`): before this the
  four 2023 exhibits were written as files of 0 pages.
- **Check round 1 (2023): two code defects, fixed test-first.** "SEGUE Tabella 8.8" heads
  a continuation page (vol. I p41): `REL_HEADING` reads it, and T88 keeps its total row.
  pypdf splits the act's header into "XIX  LEGISLA TURA" on vol. III's covers; unfiltered,
  it hid 13 Dogane covers (A1C89/O, MG7-MG18) from `is_table_cover`, and they were kept.
  `RUNNING_HEADER` now reads `LEGISLA\s*TURA`. 2024 and 2025 snapshots unchanged.

## 2026-10-19 — SQL extraction starts on 2025, tables stored as printed

- **Phase 3 starts on 2025 before Phase 2 ends; 2024 is catalogued too, for the diff only.**
  Both years are verified, so their shapes are measured on settled cuts; the column keys come
  from two years, not one, and no 2024 rows are extracted yet. By the maintainer.
- **Rows are stored as printed: one SQL table per printed table code, shared across years,
  replacing the `stg_cell` EAV design.** Each row carries year, source file, printed page, row
  order and row kind (data, group, subtotal, total); each value column keeps its printed text
  beside the parsed value. Simpler and directly queryable; the cost is that a column renamed or
  added in another year needs a migration. By the maintainer.
- **The extractor and the catalogue read the source volumes through one reader (`lib/source.py`).**
  A cut-out table is found on its source page by the crop the splitter used, stored in
  `tablesindex.segments`, so the two never disagree on what belongs to a table.
- **A ruled table's columns come from its printed grid** (`geometry.grid_header`): each column
  is the gap between two walls, each label everything printed in it. The gaps between words
  merged DOG M1's three labels into one and missed T2's header; 2025: 31 more tables get a
  header, none lost. Unruled tables keep the label reader.
- **Tables whose columns are years are stored one row per printed row and year**
  (`voce, anno, valore`), not with a column per printed year. T2 prints 2021–2025 in 2025 and
  2020–2024 in 2024: a column named `2021` would mean a different position in each edition.
  By the maintainer, for the 2025 pilot; it applies to the relation exhibits that print a year
  window (T2–T23).
- **A column renamed between editions is one SQL column; the printed label is kept per year**
  in `column_def.label_it`. 2024 EE `Importo Segnalazioni` and 2025 `Importi Segnalati` are
  `importi_segnalati`. By the maintainer. The catalogue diff compares year labels relative to
  the edition (`Anno Y-1`).

## 2026-10-19 — reading the pilot tables (ExtractTables.py, lib/extract.py)

- **A page is a header, continuation, summary or cover page.** A continuation page's grid
  stands elsewhere (EE p2: 10.9 pt right) or with other widths (Difesa 4 p255): its columns
  are its own walls, in order, when they are as many as the header's. A page before the first
  header is the table's cover and may hold no amount (DOG M1 p858). A page with neither is
  the table's printed summary (A1 p606), kept as `printed_total`, the extraction's oracle.
- **One table, one reading frame.** A page holding only a header and one operator name has
  fewer rotated characters than its upright running head (A1 p147); read in its own dominant
  direction the table came out letter by letter.
- **Records: a box between two rules is one record only where the column walls run through
  it and at most one of its lines carries a value** (T2's wrapped labels, Difesa's lists,
  2024 EE's wrapped `Causale`). Elsewhere each line is a record; a line with no value heads
  a group when it is one run of text starting in the first column (A1 operator), else it
  continues the record above (A1's wrapped description; a page that opens on one continues
  the previous page's record).
- **A subtotal prints at least two amounts and nothing else.** A1 boxes EURO and Val. Fini
  Dog. under each operator, even at 0,00; an authorisation line printing only its customs
  value was read as a subtotal and cut its operator in two (24 lines in 2025).
- **The body ends where the grid's walls end, or, where they stop at the header (A1), at the
  last line that is not the page stamp.** Every other line under the table is a note (it
  opens with a note mark: `(*)`, `1   `) or an issue; a printed amount outside the body is
  always an issue. This check found 4,103 A1 lines lost to a mid-page rule taken for the
  table's end.
- **A sign before the currency is read (`-€ 142.942,72`).** EE's credit notes counted zero
  and the column summed 9.711.703,48 over its printed total.
- **A value printed inside the height of the line above, in columns that line leaves empty,
  belongs to that line.** A1 sets some customs (and EURO) values 3-4 pt low (p181 GEM
  ELETTRONICA `105.500,00`); read as lines of their own, ~25 authorisations looked
  customs-free and entered the EURO subtotals. This, not a convention, was the 9 A1 EURO
  failures. Found by reviewing the smallest failing group with the maintainer.
- **How MAE A1 builds its EURO totals (rule of the check, confirmed by the data).** A line with
  a customs value does not count; a blank EURO on an EUR line counts as its Ammontare. With
  that, every EURO and Val. Fini Dog. subtotal matches (10 within 2 cents of conversion
  rounding), and so do the EUR, USD and CHF totals and the 2.576 authorisations. The rule is
  only the check's; no value is changed.
- **A1's grand EURO total is checked against the printed subtotals** (maintainer, 2026-10-19).
  `7.721.114.868,99` equals the printed subtotals added up exactly; the rows give 0,05 more,
  the sum of the subtotals' cent roundings. Each subtotal is checked against its rows, so
  the chain from rows to total is still whole (`totals.tsv`: `sum euro over subtotal`).
- **Pilot widened to MAE A2, MEF II, DOG M** (maintainer, 2026-10-19). What they taught:
  a header may name a total (`Totale`, `Incidenza % su totale`): only a value refuses a
  header row; `<group> Totale` with an amount is a subtotal (MEF II); a continuation page
  may draw its inner walls in short pieces (MEF II p427). A2 agrees with A1 for each of its
  159 operators (authorisations, EURO, customs value): a cross-table witness for later.
- **A year is imported by an agent loop, as step 1 checks its cuts** (maintainer, 2026-10-19).
  `import-year` skill: one `table-importer` subagent per table drafts its columns or judges
  its rows against the rendered pages; it never edits code or the agreed columns. The main
  agent alone fixes code, test-first; escalation reuses `tools/recheck.py`'s rules. Each
  table is extracted alone (`ExtractTables.py --out`) and the year assembled (`--merge`),
  byte-identical to a single run. Why an agent at all: half the tables print no total, and
  the first two trial runs found what the checks could not (Difesa 4's stray spaces, MAE B4's
  doubled header letters). Scored by `tools/eval_importer.py` on broken copies of the pilot.
- **Two words touching on one line are one word.** The source sets some words in two spans
  (Difesa 4 `THALES IT` + `ALIA.`, `MBDA ITALIA` + `.`); joined with a space, 9 cells read
  `IT ALIA`, `S.R.L . .`. A word that ends in its own printed space (T2 `Paesi `) is not
  touching. T2 prints `UE-NATO`: the pilot test had asserted the spaces the old join invented.
- **Open, for the maintainer: a word broken across two lines without a hyphen.** Difesa 4
  prints `HYPERTAC/SMITHSINTE` / `RCONNECT` in a wrapped cell. Joining the lines with a space
  (now) splits the word; joining without one would merge every pair of real words at a line
  end. Kept as printed with a space until a convention is agreed.
- **The sum rule is stored with the data** (`column_def.sum_sql`, 2026-10-19). The interface
  worktree summed A1's `euro` as printed and got 385 M against a printed 7,72 bn: the rule
  lived only in `columns.tsv` and the checks. Each summed column now carries the SQL a data
  row adds (`CASE WHEN val_fini_dog_raw IS NOT NULL THEN 0 ELSE COALESCE(euro, CASE WHEN
  valuta = 'EUR' THEN ammontare END, 0) END`), generated from the same `columns.tsv` line the
  checks read, and a test runs it in SQLite against the checks' sum.
- **The importer eval found two defects the checks could not** (first run: 10/10 broken
  tables caught, 2 of 8 correct ones failed, both rightly). A value-shaped last line of a
  wrapped description (`CAL.` / `5,56`, `(CLIN` / `5)`) was a row of its own: 45 in A1, 13 in
  DOG M; only a value in a non-text column makes a line a record. A1's summary page cut a
  three-line label to its first line, dropped `Totali parziali per tipo valuta:` and filed the
  percentages under the amounts' labels: a label runs until its `:`, a line with no value
  after a closed label heads the lines under it, a value before `%` is `<label> (%)`.
- **A text printed twice a hair apart is printed once** (MAE B4 fakes bold so: `AArreeaa`,
  or `Area Geografica` twice, by whether the 0.2 pt shift splits the run). A repeated glyph is
  the same glyph only within half its own width: two real full stops (`S.p.A..`) stand a whole
  width apart. Both forms are
  dropped in `geometry.lines_of`, so the catalogue and the extractor read the same text.
- **MEF II's `Ditta` is carried down** (maintainer, 2026-10-20: "table II is a visualisation,
  not raw data"). The company is printed on its first line and in its `<Ditta> Totale`; every
  line between is that company's. New column type `carry` (`columns.tsv`): the name fills the
  lines under it up to the subtotal, which must name the same company, or an issue is recorded
  and nothing is overwritten. 2025: all 3.991 lines named, no issue. (The 2 issues first
  reported, `AVIO S.p.A.` vs `AVIO S.p.A.. Totale`, were mine: the overprinted-bold rule
  dropped the second of two full stops. The importer eval caught it; the rule now compares a
  repeated glyph with its own width, and M too reads `AVIO S.P.A..` as printed.)
- **Tables are stored as facts; the printed table is rebuilt from them** (maintainer,
  2026-10-20: "tables in reports are often visualisations of raw data; a total is generated,
  not a row"). Each SQL table holds its data rows only; a group printed once is a column on
  every row (`group`, `carry`). Every figure the table prints that is not a fact (subtotal,
  total, summary line) is in `printed_figure`, at the place printed; `view_def` says how the
  table is laid out. `lib/views.py` rebuilds the printed table from the database alone
  (`from_db`, `render`): headings, carried names on their first row, subtotals and totals
  showing the **printed** figure, flagged with the facts' sum where they differ (maintainer's
  choice: the official figure is the printed one). The rebuild is the import's check: for the
  8 pilot tables it reproduces the print row for row (29.000 rows, no difference), and a
  plain `SUM` is right (MEF II `totale` = its `Totale Complessivo` to the cent). Why not
  store the printed rows: a user summing a column counted subtotals and totals too, and the
  official rounding (A1's total is the sum of rounded subtotals) cannot be regenerated.
- **A summary table agrees with the table it summarises** (`lib/data/views.tsv`, checked when
  the year is assembled). MAE A2 = A1 for all 159 operators (authorisations; EURO and customs
  value equal to A1's *printed* subtotals, rounding included). DOG M1 = M in euro for all 200
  M1 lines (190 names). A first comparison of mine said M1 disagreed: I had merged names M1
  keeps apart, and misread `AVIO S.P.A..` (above).
  What does not rebuild M1 from M: M1 splits some names over two lines (`CPM ELETTRONICA SRL`
  twice) by a key M does not print, counts operations (17.806) where M prints lines (6.245),
  and adds `Utilizzo anni precedenti` once per authorisation while M repeats it on each line.
  So both are stored, and their agreement is a check, not a rebuild.
- **MAE A1: which amount goes with which item** (maintainer, 2026-10-21, on the A1 matching
  page: A.C.S.A. p66 and CERATIZIT p114). An authorisation (from a line printing a date, within
  an operator) prints amounts on the left and items on the right, not always side by side. As
  many amounts as items: the k-th goes with the k-th (CERATIZIT: four amounts stacked one line
  apart beside four items three lines tall). Fewer: "one amount covers every item in line and
  under it, until the next amount" (A.C.S.A.). A line printing an amount and no quantity is
  the item above, wrapped: its Materiale moves to that item, its Valuta stays with the amount
  (moving it too broke the EUR rule of the EURO sum). Stored as column `riga_importo` (type `link`,
  `columns.tsv`): on each item, the `row_ord` of the row whose amount covers it; every amount
  is still stored once, so sums are unchanged (every A1 check as before). 2025: 2.316
  authorisations with one amount, 82 with as many amounts as items, 171 with fewer; 164
  wrapped descriptions back on their items. The 7 the rule left open went back to the page
  (same day). One item with two amount boxes, the second on a line of its own (FABARM p142,
  LEONARDO p278 p302, MBDA p340 p346, RING MILL p391): "two rows, one per amount, keeping the
  same item description for both"; the second row gets the item's Unita' Misura, Materiale,
  Tipo and Cat, not its quantity (counted once), flagged `copied from row N`, and the
  rebuilt view leaves them off that line as printed. LEONARDO p260 dates an item whose amount
  boxes are empty: "a new row with an amount of 0", stored `ammontare` 0 with `_raw` NULL,
  flagged. 2025: every one of 7.946 items linked, no issue.
  Each row also names its authorisation (maintainer, same day, asked by the interface: rows
  filtered by operator gave no clue how they group): column `riga_autorizzazione` (type `unit`),
  the `row_ord` of the dated line that opens it. A1 prints no authorisation number, so it is
  an id derived from the print, valid within one year's table, not an official reference.
  2025: 2.576 authorisations; no amount spans two, none spans two operators.
  Both named `riga_*` (maintainer, same day): a row of this table, not a value of the report,
  and not to be joined with the authorisation code MEF prints (`numero_autorizzazione`).
- **Nested rows keep an id** (maintainer, 2026-10-21, general rule): when a table's rows nest
  (several lines under one printed unit), the import stores on every row the id of its unit,
  a `riga_*` column (`row_ord` of the line that opens it), so the grouping the print shows by
  layout is not lost when the table becomes rows. The unit and where it ends are agreed per
  table, like any column. First: MAE A1 (`riga_autorizzazione`, `riga_importo`).
  Nested means the layout shows the grouping (something printed once covering the lines under
  it); such a table always gets the id. A table that prints every line complete is flat, even
  when lines share an authorisation the print does not show (Dogane M): no id is invented.
- **Dogane M: flat, no authorisation id** (maintainer, 2026-10-21, on the M authorisations page:
  M is not a nested table).
  M prints operator, currency and the authorisation's amount on every line, no authorisation
  number, lines sorted by material: 891 of 2.895 operator+currency+amount groups are not on
  consecutive lines, and in 71 the year's progress plus Utilizzo exceeds the amount (two
  authorisations of the same amount: FIOCCHI 120,00, four lines adding up to 240,00). The
  maintainer: "Tab M does not easily allow to connect to the source authorisation ... Store
  no id." `Utilizzo anni precedenti` is "the amount already exported in previous year reports
  for the same authorisation (or authorisation sub-amount)": a figure of the authorisation,
  repeated on its lines, never added up across lines (it has no `sum` rule).

- **Companies: ArmTrace's own id** (maintainer, 2026-10-21/22; design in plan.md Phase 3
  step 6). `lib/data/companies.tsv` (`id`, `name`; DB table `company`) and
  `company-names.tsv` (each printed spelling, its id, `how`). A table naming a company gets
  `id_ditta` (type `company` in `columns.tsv`): MAE A1/A2, MEF II, Dogane M/M1. The printed
  name stays as printed; a name with no id is NULL with an issue. `tools/companies.py`
  matches only spelling by itself (`lib/companies.fold`: case, accents, punctuation, spacing,
  a legal form dotted or written out); a company with no candidate gets a new id; a cluster
  of candidates (another legal form, a cut name, all of one name's words in another, a near
  spelling) goes to the maintainer (`--same`, `--apart`). 2025: 340 printed names, 192
  companies, 25 clusters decided by the maintainer. Not the same company: TEKNE / TEKNEL,
  PRAVISANI S.P.A. / DOTT. MARIANO PRAVISANI & C., FINCANTIERI / FINCANTIERI NEXTECH,
  LEONARDO / LEONARDO CAE ADVANCED JET TRAINING; AVIO S.P.A. / GE AVIO S.R.L. and THALES
  ALENIA SPACE ITALIA / THALES ITALIA on Claude's knowledge of the companies (Avio's aero
  business sold to GE in 2013; Thales Alenia Space is the Thales-Leonardo space venture),
  the maintainer agreeing. The same company under another legal form (SECONDO MONA,
  UMBRIA AEROSPACE SYSTEMS) is one id. BERCELLA S.R.L. and BERCELLA SPA, first one id, are
  two (maintainer, 2026-10-25): MEF II, Dogane M and M1 print them as two operators. The
  bare `BERCELLA` of Difesa 4's list stays with BERCELLA SPA, no table telling which.
  The tables' own evidence comes before the maintainer's question (maintainer, 2026-10-25):
  a register number, a table grouped by company printing two names apart, is looked up and
  shown with the cluster; the maintainer is asked only what it leaves open.
  These decisions are open to a witness: when Difesa A5/2 (the national register of
  companies, with register numbers) is imported, any register number under two ids, or id
  under two register numbers, is reported to the maintainer (maintainer, 2026-10-22).
  Every decision, a merge or a split, stays open: when a later table shows otherwise it is
  reported, never changed by itself. So is a table grouped by company (MAE A1's operator,
  MEF II's `Ditta`) printing one id as two groups: 2025, MEF II prints BERCELLA S.R.L. /
  BERCELLA SPA and FINCANTIERI S.P.A. / FINCANTIERI CANTIERI NAVALI ITALIANI as separate
  groups (a bank may report a company under an old and a new name: a doubt, not a proof).
  FINCANTIERI stays one id (2026-10-25): its bylaws (statuto, February 2026) name the company
  incorporated in Rome on 29 December 1959 "FINCANTIERI S.p.A." (codice fiscale 00397130584);
  "Fincantieri, Cantieri Navali Italiani" was that same company's name as an operating
  company from the 1980s. The MEF II warning is that old name, not a second company.
- **Difesa A5/2: the register of companies, by event** (maintainer, 2026-10-22). Each printed
  line is a row of its year, traceable to its page: `numero_iscrizione`, `denominazione`, one
  of `data_iscrizione` / `data_sospensione` / `data_cancellazione` (the list it is printed in:
  `event <WORD>` in columns.tsv; with no date printed, the edition's year, flagged),
  `motivazione`, `id_ditta`. No list column and no item number (maintainer: "if a company is
  in this table, it means in some year it was inscribed"). The register across years, one
  row per company, is the view `registro_imprese` (name, id and reason printed last), built
  in the year database and again on the site, where the years meet: so no row holds two
  years and no year's database is edited by another. Read by `lib/extract.read_list`: no
  grid, each value known by its shape and placed by position (the text layer of p1278 gives
  numbers after the last reason); the count in each list heading is checked, a gap in the
  numbering is an issue. 2025: 95 lines, 2024: 65 (one suspension), all counts PASS.
- **Summaries checked per company id** (2026-10-22): MAE A2 against A1 and Dogane M1 against
  M are grouped by `id_ditta` (`lib/data/views.tsv`), no longer by the name as printed with
  its cut-name and same-letters fallbacks (`views._match`, removed): a company's lines add up
  whatever their spelling. 2025: 477 + 157 PASS (667 per printed name before: M1's 190
  names are 157 companies).
- **The register number identifies a company first** (maintainer, 2026-10-22): a name
  printed beside a register number that already has an id takes it before any name
  matching (`how` = `register <number>`); name matching only covers what no number settles.

- **Lists of companies in a cell: a list of ids** (maintainer, 2026-10-24). Difesa 4's
  `DITTE ITALIANE PARTECIPANTI` gets `id_ditte` (type `companies`): the ids of the companies
  the cell lists, a JSON list in printed order (`json_each` reads it), null for a name with no
  id yet; the cell stays as printed. Split by rule (`lib/companies.split_list`: commas, `: `,
  `. ` before a capital; asides in brackets and footnote marks are no part of a name). A name
  only a list prints never makes a company by itself: the maintainer decided all 117 on a
  matching page (72 to a known company, 39 new, `Altre aziende italiane partecipanti` not a
  company: id 0, left out of the list; `CONSORZIO SIGEN LEONARDO` two companies, a comma left
  out: `34+177`; FIMAC to FIMAC S.p.A., MI.TEL TELEOPTIX new). Any other table that lists
  companies in a cell takes the same type.
- **`riga_*` ids are unique with the year** (maintainer, 2026-10-24). Every row of every
  table carries `year`, the edition it was read from; the site puts all years in one table.
  A `riga_*` value is a `row_ord` of its year's table, so the key of an authorisation (A1, F1)
  is (`year`, `riga_autorizzazione`), and a join on `riga_importo` also matches `year`. Not a
  number made unique by itself (year folded in): the year is already on the row, and an id
  that looked global would invite following an authorisation across editions, which A1 and F1
  cannot support (no printed number). Tables that print an official number (MEF EE, Dogane M)
  are the ones to join across years.
- **Two-level headers: one row per item and year** (maintainer, 2026-10-24). A year window
  with several measures per year (MAE T10, T11, T13, T20, T23: `Anno <year>` over `N. |
  Valore in € | %`) is stored as T2 is: one row per printed row and year, `anno` plus one
  column per measure. T13 and T23 print two breakdowns of one total (`Categoria (Military
  List)` 001–022, then `Tipologia`), each label printed once, rotated, beside its block: one
  table, the label a `group` column, each block checked against the total. Annesso 3B
  (`DIFESA/A2C6/3B`, `INCASSO` over 2022–2025): one row per authorisation and year too (the
  maintainer weighed a wide row mirroring the page, then chose this); `Importo autorizzato`
  and `Residuo` are stored once, on the row of the edition's year (NULL on the others, so a
  sum is the printed one); `Nel quadriennio` is a printed figure, each authorisation's four
  years checked against it.
- **Reading two-level headers** (2026-10-24). `geometry.grid_header` returns, for a header on
  two grid rows, each column's own label and the one over it (`over`): from the upper row
  down (T10: `Anno 2022` over `N.`), or from the lower row up when the upper row's floor runs
  only under its wide label (3B: `INCASSO`). Rule edges closer than 5 pt are one (a
  highlighted column's fill box); the lower row ends at a floor as wide as the grid; columns
  the first body row has beyond the header (T13's stub) are unlabelled columns. A label is
  stored as printed, top first (`Anno 2022 / N.`). New column types and rules, all in
  `columns.tsv`: `block` (a label in a cell spanning a block of rows, rotated in T13/T23:
  read from the text printed across the table, `SourcePage.get_texttrace(across=True)`);
  `rowsum` (a row's own printed total, a figure); `once`; the gap between two year blocks
  (T20) is no column, and text in it is an issue. A total in a box of its own under the grid,
  with its own labels (3B's `TOTALE INCASSO`), is the table's total row, each value under the
  column of the same label. A row label printed left of its line's walls (T20's `Altri`) is the
  first column's. Two words joined without a space where the second starts inside the
  first's printed space only for a number cut in two (3B `  3 ` + `2.288,00 €`; the page
  prints 32.288,00 €): words also overlap across a real space (DOG M `BENELLI ARMI`).
- **MAE summaries without a ruled body: B4, D, G1, G2, I, F1** (2026-10-24, columns agreed
  by the maintainer the same day). An area printed once above its countries, in a column the
  header labels (B4's `Area Geografica`), is a `group` with a label: a printed column, blank on
  data rows. F1 is A1's layout for imports (links and ids as A1's). Reading rules, all tables:
  a wall starting right under the header divides the cell above it (B4 from p2); a header cell
  holding two agreed labels with no wall between them is split between their words, at a body
  wall if one stands in the gap (F1 `Ammontare EURO`); the grid runs to its last wall, however
  short (B4 p682: a second area under the first); a subtotal may print a count beside its
  amounts (B4's `22 | 37.468.488,89`); a value may carry a comment in its cell, kept as printed
  and read without it (`265.139.737,31 (pari a 3,43 %)`: A2's shares, a note before, are now
  in its total row's text); after a subtotal, a text-only line opens a group even at a page's
  top (I's OCEANIA); where a heading would be, a footnote is a note (`(*) ...`, or a sentence
  of eight words or more: `LE AUTORIZZAZIONI CON VALORE NULLO ...`); a page with no header
  whose first amount is on an agreed summary line is a summary page (F1's last); on a summary
  page `(pari a N %)` is a percentage and a second value on a line is labelled `(2)`; the page
  stamp is furniture even after a note. Checks: B4, D, I and G2's totals against their area
  subtotals (`sum over subtotal`, as A1's EURO total: the countries are rounded, the areas are
  not; B4's countries give 3 cents more); the `di cui` and `Totale ai Fini Doganali` lines (no
  column holds them) are kept, UNCHECKED.
- **Two defects the importer found** (2026-10-24, fixed test-first). A summary line in the grid
  known by its `totals.tsv` label (T20's `Altri`, the `di cui` shares under B4, D, G1, I's
  totals) is kind `line`, of no group: it was a subtotal of the area in progress (D's shares
  filed as OCEANIA's). A word reaching into the grid's columns is the grid's (F1 p17 `LEE Srl`,
  an operator heading starting in the margin, its middle 0.4 pt out: it was dropped and its 40
  rows went to LARIMART), and any other word beside the grid within its height is an issue,
  never dropped silently; re-extracting every table found no other. All six importer PASS.
- **What the six tables say** (2025). T13: Military List category and type (MATERIALI,
  TECNOLOGIE, SERVIZI, RICAMBI) are two codes on every item (A1's `Cat.` and `Tipo`, legend p69):
  both blocks add up to TOTALE; A1's quantities give each of T13's 2025 `Numero` figures
  exactly, and the printed TOTALE `Numero` is 1 off in 2022, 2023, 2025 (5 FAIL, the print's).
  T23 (imports): the categories add up to MATERIALI, not TOTALE, in every year; the report does
  not say why (maintainer: check them against MATERIALI, `columns.tsv`). T20: 2024's `Primi 10
  Paesi` is 2024's own top ten, not the rows' sum: figures, not facts (maintainer). 3B: the
  print numbers 180 twice and skips 42-53 and 365.

## 2026-10-19 — 2022: shifted fonts read back, export stamp as witness, Dogane outside the MEF vocabulary

- **Scanned Difesa annexes are declared, as in 2023** (`editions/y2022.py`): vol. I
  p999-1017, Annesso 2 → `DIFESA/A5/2`, 3A-3C → `A2C6`, 4 → `DIFESA/4`. Annesso 1 is the
  Gazzetta Ufficiale's Elenco Materiali, pasted in (p958-998), no table. The Interno
  section is a cover and a blank page (trash).
- **A shifted font is read back, not given up** (`pageio.decipher`). The pages
  `is_ciphered` flags on 2022 vol. I (p938-950: MAE N1-P2) are Identity-H fonts whose glyph
  index is the character code less 29 (`patterns.CIPHER_SHIFT`); shifted back they read
  exactly ("TAB N1", amounts, country names). The earlier note called them unrecoverable.
  Only shifted lines of a flagged page are touched. Other years flagged (2016-2018) are not
  yet checked for the same shift.
- **The MAE export stamp names its table** ("MAECI - UAMA - CENTRO INFORMATICO Pagina 1 di
  1 TAB M2", `patterns.STAMP_LINE`, style 9). A stamp is no prose mention, so MIN_RUN does
  not apply: 2022 B5 and M2 are one page each and had been dropped (2023 found them by
  bookmark; 2022 has none). A table's trailing page whose stamp names another report is not
  the table's (`pageio.trim_foreign_stamp`): E no longer takes the VALORE summary (p798),
  which stays untabled as in 2025.
- **On a Dogane page the vocabulary does not filter style 3.** 2022 vol. II's MEF ELENCO
  prints "Tabella AA" alone on a line, so `read_index` takes it for the volume's index, and
  its 12 codes rejected every Dogane "TAB. M". Dogane codes are their own space (as for the
  family vote, 2023). `read_index` itself is unchanged, because the 2012 index has the same
  shape.
- **A caption glued to the keyword still names the code**: "operatoreTAB. M1" (vol. II
  p927, p938, p941), in `INLINE_CODE` and `ontology.DOG_CODE_RE`. Only a lowercase letter
  then exact `TAB.`; the uppercase join of 2024 ("MALTAB.M.A.") still reads nothing.
- **FG's 2022 relation title** says "per istituti di credito" where 2023 says "per
  intermediari"; both name FG.
- **The printer's barcode leaf is blank** (`pageio.is_blank`): vol. II ends "PAGINA
  BIANCA", then a page with only "*190670036670*"; MT13 had kept both.
- 2023, 2024 and 2025 snapshots unchanged by all of the above.
- **Check round 1 (2022): one code defect, fixed test-first.** LGP's last rows and total
  open vol. II p9, above IAA, in a font whose euro sign pypdf reads as "Φ"; the
  continuation test looked for "€" only, so the exhibit stopped at p8. A head holding the
  open exhibit's grand total now continues it too (`pageio.relation_exhibits`). 2023-2025
  snapshots unchanged.
- **2025 table list: eight "singleton V2" notes gone, pages unchanged.** MAE M2, N2, O2 are
  one-page tables their stamp names; style 9 keeps them, so they are no longer a discarded
  one-page hit, and the note (which also leaked onto the Dogane M2/N2/O2 of the same bare
  code) is no longer written. `tests/golden/2025-tables.tsv` regenerated for the notes
  column only; the 2025 snapshot is byte-identical.

## 2026-10-19 — public explorer: static page, database in the browser

- **The explorer is one static page that runs SQLite in the browser (sql.js 1.10.3), no server.**
  Read-only by construction (`PRAGMA query_only` on the visitor's own copy), free to host, nothing
  to guard. By the maintainer: simple, effective, free.
- **Hosting: GitHub Pages; the repository is public.** Cloudflare Pages is the same thing if that
  changes.
- **The whole file is downloaded for now (pilot: 4.1 MB); switch the loader to HTTP range reads
  (`sql.js-httpvfs`, chunked) before it passes about 30 MB.** A full year is expected at 30–80 MB
  and GitHub refuses files over 100 MB. Only `start()` in `web/app.js` changes.
- **Italian only; no LLM in v1.** Curated questions plus an editable SQL editor show what the
  database allows without a model that can be wrong; the MCP/LLM layer keeps its own phase.
- **Rows link to the official PDF on camera.it (`#page=<pdf_page>`), never to a copy.** The
  manifest has the URL of every volume; hosting the PDFs would add a second, unofficial source.
- **Printed text is shown, parsed values only sort and compute.** A column with a `_raw` sibling
  shows the `_raw` text; a dash stays a dash.
- **13 curated questions on the pilot, each checked against the report.** Values read on their
  source pages (T2 p23, A2 p605, M1 p1901, II p1436); the per-country sums of MEF EE equal the
  92 country totals printed in Tabella GG, and the per-company sums of II its 157 printed
  subtotals: the country and company printed once per group are carried to the rows that follow.
- **MAE A1's EURO column is not additive as stored.** It is blank on EUR licences (the value is
  `ammontare`) and excluded where a customs value is printed: the extractor's rule
  (`columns.tsv`: `sum else ammontare@valuta=EUR unless val_fini_dog`) is not in the database, so
  `sum(euro)` gives €385 M of a printed €7.72 bn. The page warns on A1 and the questions write the
  rule in SQL; the database should carry it.
- **Published from a local build to the `gh-pages` branch, one commit with no history**
  (`tools/publish_site.sh`). CI cannot build it: the sources and `Out/` are not in git. The code
  history stays on the code branches; the published data is reproducible from them.

## 2026-10-21 — explorer: two views, per-column filters

- **Only Tabelle and SQL remain; the Domande and Metodo views are removed** (`web/domande.json`
  with them). By the maintainer. The checks made for the questions stay recorded above.
- **Every column header sorts and filters**, in the table list and in each table: text is
  searched as shown; on numbers `>1000`, `<=5`, `=0`, `10-20`, Italian or plain notation.
- **A table page shows its rows only: no printed totals, no notes.** By the maintainer.
- **A column printed under several labels (T2: one per year) is headed by its SQL name.**
- **Built on the regenerated 2025 database** (`sql` branch, 2026-10-20): data rows only, no
  `row_kind`; headings, subtotals and totals live in `printed_figure`, the layout in `view_def`.
- **"Come stampata": the table rebuilt as printed, in the browser.** A switch on the table page
  swaps the rows for the printed layout: group headings, a name carried on its group's first row
  only, subtotals, totals and summary lines from `printed_figure`, a band at each page linked to
  the PDF. `printedRows` in `web/app.js` ports `render` in the extractor's `lib/views.py`; the
  database stores nothing twice. Checked row for row against `render` on the 8 pilot tables
  (23,202 rows, identical). A change to `render` or to `view_def`'s keys changes `printedRows`
  too. By the maintainer: a switch, not a separate view.

## 2026-10-22 Explorer: files addressed by content, no stale publish

- **The build addresses the database, `app.js` and `style.css` by content** (`name?v=<12 hex of
  SHA-256>`, `build_site.stamp`). Pages lets browsers reuse a file for 10 minutes; after a
  publish, a browser kept the older database and showed A1 without `riga_autorizzazione`.
- **`publish_site.sh` refuses a `site/` not built from the current `web/`** (stamps taken out
  before comparing). A `site/` left from 19 October went out labelled with that day's HEAD.
- **The rows view hides the import's link columns and company number** (`id_ditta`; `view_def.link.col`, `.unit_col`: A1
  `riga_importo`, `riga_autorizzazione`); they are not printed. CSV and SQL keep them. By the
  maintainer.
- **A column the year leaves empty is still shown** (A5/2 2025: `data_iscrizione`,
  `data_sospensione`, no printed header): the table's columns are the same every year. By the
  maintainer.

## 2026-10-23 — 2021: volume I in two tomi, tomo II reprints the MAE section

- **The three files are read as one document, in folio order: TOMO_I, TOMO_II, VOLUME_II.**
  The covers say so ("VOLUME I - TOMO I", folio 1; "VOLUME I - TOMO II", folio 790; "VOLUME
  II", folio 1629), and the manifest URLs agree (`005v01_t1`, `005v01_t2`, `005v02`). The
  filenames make TOMO_II and VOLUME_II both "volume 2", so `--volume all` now lists every file
  in reading order instead of asking for each volume number (`lib/volumes.collect_jobs`).
  `V<n>` in filenames stays document order: V1 tomo I, V2 tomo II, V3 volume II.
- **Tomo II p3-774 is tomo I p18-789 again, word for word** (page by page comparison of the
  text): the MAE relation and all 61 MAE tables. Only tomo I has the VALORE page (p562) and the
  export's page list (p790). The engine's existing rule keeps the first copy (tomo I); the 61
  tomo II copies go to the trash, each as its own `dropped-copy` run naming the kept volume
  (`emit.split_at_copies`), and they are not rows of `tablesindex` (`build_index.index_rows`:
  one row per key). The page check accepts a table in the trash only as such a copy
  (`page_check.COPY_REASONS`). Keeping tomo I's copy (first printing, the only one with p562
  and p790) was confirmed by the maintainer, 2026-10-24.
- **Tomo II p776-841 is the Difesa section, scanned, as in 2022 and 2023**; the annexes are
  declared in `editions/y2021.py` (annesso 4 is printed before 3C). p828 is the covering
  letter, not a table.
- **A table found in the text stops before a barrier page** (`pageio.stop_before`): a scan
  (no text layer), the heading of the next Dogane allegato, or the MAE export's page list. The
  reprinted P2 ran over all 66 scans (past the stamp trim's cap), Dogane A1C2/P2 and MG17 over
  the All. 2 and All. 3 openings with their currency and country lists, MAE P2 over the page
  list. 2022-2025 snapshots unchanged.
- **No "Tabella 7" is printed in 2021; the table is filed as MAE/T7 anyway** (maintainer,
  2026-10-24). The table that is T7 in 2022 (exports by geographic area over four years) is on
  tomo I p40 (printed 38) without a caption. No detector can name it, so `editions/y2021.py`
  declares it, like the scans: `MAE/T72021V1P38.PDF`, source `declared`. The verifier names it by its
  title, as it does the MEF exhibits (`VerifyTables.EXHIBIT_TITLE`), asked only when the code
  is absent, so a T7 that prints its caption is judged as before.
- **`V<n>` names a file by reading order everywhere** (`volumes.report_at`): the page renderer
  and the checker eval looked the source up by the volume its filename claims, which for 2021
  was ambiguous (V2) or missing (V3). Four checkers rendered by hand before the fix; their
  tables were re-checked.
- **Check round 1 (2021): 161 PASS, no code or convention FAIL from the checkers.**

## 2026-10-25 SQL extraction: the caption is kept

- **What a table prints above its header is stored as its caption** (maintainer, 2026-10-25):
  `view_def.caption`, per table and year, one printed line per line, as printed: the lines
  above the first header, a cover page's lines, and for a list (Difesa A5/2) the text before
  its first item. Before, the extractor stored the grid, the notes under it and the totals,
  and dropped the caption, although it says what the table holds (T3: the columns are
  five-year periods; Dogane M, N, O, P differ only by `Tipo di operazione`). The page stamp
  and the Parliament's running head are left out; an amount above the grid stays an issue.
  The caption is text: no value is read out of it (maintainer: no `tipo_operazione` column).

## 2026-10-25 SQL extraction: the drafts page, and one rule per kind of choice

- **87 tables agreed** on the drafts page (maintainer, 2026-10-25): 39 drafts approved, and
  48 siblings their importer saw print the same header, with the same lines; a sibling whose
  header differs is refused at extraction, never read under another's columns.
- **Not imported: charts** (Difesa 3C; MEF GF, NN, OO, PP): no rows, listed in the catalogue.
- **The year a value refers to is `anno`** in every table that prints one column per year
  (one row per printed year: the `years` type), and in a table printing one block per year
  (T12, T21: `anno` a block). `year` stays the edition. Periods (T3) are `anno_da`, `anno_a`.
- **A row's parent is `riga_<unit>`**, the `row_ord` of the row opening its unit, as A1;
  `row_ord` is the row's own number. One unit name, singular (`riga_movimentazione`).
- **MEF: a line printing no authorisation number belongs to the line above that prints one**:
  `riga_autorizzazione` (type `unit`), that line's `row_ord`, as the approved EE1 draft
  (maintainer, 2026-10-25, choosing EE1's convention over repeating the number): MEF II, EE,
  EE1, FF, FF1, GG, GG1, II1, JJ and every table of that layout. Nothing is copied down.
- **A correction the maintainer authorised** (Difesa 3A's three dates, T4's band `01-ott`,
  `Nessuna movimentazione` as 0) stores the corrected value; the row's `flags` say
  `corrected: printed '<text>'`, and `_raw` keeps the printed text where the column has one.
- **Banks get an id from a bank list matched by name**, as companies: `id_banca` on every MEF
  row naming a bank. The CAB is the branch, not the bank (the same bank prints CAB 01600 in
  KK1 and 01000 in AA): stored in its own column.
- **The bank list** (`lib/banks.py`, `lib/data/banks.tsv`, `bank-names.tsv`): a bank is its
  printed name with the `(CAB …)` left out, spelling set aside as for companies; `id_banca`
  (type `bank`) and `cab` (type `cab`, the branch printed with the name) on MEF AA, BB, CC,
  DD, FG, KK1, LGP and their relation exhibits; `tools/companies.py` assigns new banks in
  the same run. MEF KK prints the ABI (the bank's code) and no name: no `id_banca` there yet.
- **Corrections the maintainer authorised** are listed in `lib/data/corrections.tsv` (table,
  column, printed, corrected): only a value printed exactly so is corrected, `_raw` keeps it.
  `Nessuna movimentazione …` in a value column is a row of 0, the text in its flags.

## 2026-10-26 SQL extraction: reader rules from the 2025 checks

Each fixed test-first, from an importer's FAIL or a refused header:
- A double rule (two walls under 4 pt apart) is one wall (T7, T81); a header on three rows
  (years, a label under each, two columns under it: T81–T88); two measures under one label
  are taken in printed order; a label broken inside a word, or spaced by the text layer
  (`N umero`), is the agreed one.
- A header in one ruled box with no inner wall is split by the agreed labels (B6, REL/UE);
  unlabelled columns left of the grid, a stub label printed under the header (KK1), a last
  label right of the box (E) complete it; an empty header cell between two boxes is no
  column (T17); a two-level label matches by its own (lower) label too.
- A block's label is the whole of its cell on every row of it (T7, T12); a block printed
  under no header cell takes the year line over it (`Anno 2022`, T21); a header printed
  again in the grid is skipped.
- Totals: a total naming a measure adds that measure over the blocks (T7); a total under
  one block, or after another total, adds the rows since (T12, REL/SALDI); a subtotal
  naming its carried value adds that value's rows (MEF AA's Deutsche Bank); a total row of
  the grid is checked by its sums even when `totals.tsv` names it; a row total over several
  columns (`rowsum a+b-c`, T15, T16, T17); an agreed summary line under the grid, or in a
  box under a column (Difesa 3A), is read as a summary; `(*) …` closing a box is a note.
- A unit opened by a text column (B6, B7: a country) never joins its lines into one record;
  the page stamp inside the grid is furniture; the Parliament's running head does not decide
  which way a page reads (Dogane A1C89 O, O1, O2); a table that reads no row is an issue.
- Kept as printed, FAIL for the maintainer: T16's LGP total (54,01 over its rows), REL/SALDI's
  `Totali (Imp + Esp.)` (10 cents), B1 and B7's euro totals (3 cents), C1's LEAT subtotal
  (euro added into the customs value), T12 and T13's `Numero` (1 unit).

## 2026-10-27 SQL extraction: the MAE summary tables of one layout each

The tables refused so far (T1, T3, T4, T5, T6, T9, T14.1, T14.2, T15) are read as the
maintainer agreed (2026-10-25), each layout named by a mark in `columns.tsv`, not by the
table's key, so a later edition printing the same layout reads the same:
- `periods` (T3): year columns, each a span of years, stored as `anno_da`, `anno_a`.
- `anno` (T9): a year per printed column, a measure per printed row, known by the unit its
  cells print: one row per year.
- Bare years repeated (T4): the k-th run of years is the k-th measure; a measure printed on
  the line under the last run's values (T4's %) belongs to the record above.
- `scale <col>`, `rank` (T6): under each year a value, its unit, its rank, no label each;
  a word goes to the nearest year, its part by shape; the value stored in euro, the unit as
  its multiplier, the printed number in `_raw`. A zero alone (`0,0`) is nothing that year.
- `text` on a year column (T14.1, T14.2): two years side by side, each its own top 15; a
  half's columns are the walls; a rank alone, or a name's other line, belongs to the nearest
  record; the k-th records of the halves are row k, ranks equal or an issue. Each year's
  `Primi 15 operatori` adds that year's rows (`sum rows`, every year: each half lists its
  own operators, unlike T20's).
- `under <col>` (T1): a value over its count in one cell, sections repeating the header; the
  label lines between two rules across the table go to the nearest record; `Variaz. Y/Y-k`
  is stored on the row of year Y-k; a `-` printed apart from its figure is its sign.
- `colour` (T15): `scadute` read from the fill of each value's cell, by the legend's swatch
  nearest in colour (two oranges, 0.8 and 0.75, are one); its row by the label between the
  same two rules. A filled shape with no stroke is a shaded cell, never a rule, drawn as a
  box or as lines (`geometry._shaded`). A row check a row cannot compute (T15's total prints
  no `scadute`) is UNCHECKED. T15's total `AGT + LGP + LGT` adds every row (`totals.tsv`).
- Also: H1's Tipo code glued to the material (`(P/N01`) is cut where a short digit tail
  falls past the wall; a summary starting on a page that repeats the header (H1 p110), or
  under the last rows of a page with no grid (L p168), is the summary; an operator heading
  on two lines is one (L); a legend line, or text across the walls of value columns (T15's
  `Totali per anno`), is a note.

## 2026-10-30 SQL extraction: boxes, reprints, white rules; the 2025 company clusters

Reader rules, each fixed test-first after the year's first full merge showed names doubled
and MAE N1 read as one page of five:
- A heading's second line is on its first line's page: a heading closing a page with no row
  under it and printed again atop the next is one heading (A1 `CALZONI S.r.L.`, p106-107;
  it doubled hundreds of names in A1, A4, C1, E, F1, L).
- The box the rules crossing a unit's column draw (a `carry` column, or one opening a
  `riga_<unit>`) holds one value of it. With one record in the box, a line printing only
  the unit's value, and nothing the record prints already, is that record's (N1: a licence
  over its row, its date and previous licences under it). With several, the column's lines,
  closer together than records are, are joined onto the box's first record (P1 centres an
  operator's name in its box; N1 rules each movement but not the operator's column). Only
  rule pieces covering the column count: a level joins every piece at its height.
- A newly printed name or licence carries nothing of the one above: P1's and P2's
  `nessuna movimentazione` rows no longer take the previous operator's `IM`/`EX`. A name
  printed again atop a page (O1 p188) is the same unit.
- A header printed again as on the first page (N1's `Licenza` over `Data Aut.` in one cell)
  is the header.
- A rule drawn in white only is no rule (N1 p183 paints thin white boxes across the
  operator's column; `geometry._white`). A word printed twice over itself is read once
  (N1 p182).

The 2025 company clusters, by the maintainer: Difesa Annesso 3A's short names and Dogane's
names cut short or spelled otherwise go to the full company (`company-names.tsv`), and
`CENTRO PER GLI STUDI DI TECNICA NAVALE` is a new company (361). Two short names in 3A
could each be two companies; the evidence, beyond 2025's rows (which print none):
- `RHEINMETALL` is Rheinmetall Italia (128), not Leonardo Rheinmetall Military Vehicles
  (284): the 2024 edition's 3A prints `RHEINMETALL` on authorisations from 2021 on; LRMV was
  announced in October 2024 and cleared by the Bundeskartellamt on 20 January 2025, after
  2025's first authorisation (14/01/2025). RWM ITALIA is printed under its own name.
- `THALES` is Thales Italia (192), not Thales Alenia Space Italia (191): the 2024 edition's
  3A names it in full (`THALES ITALIA`, n. 117); Thales Alenia Space is in no 3A read. An
  inference: 2025 shortens every name.
Ids 359 (`Totali parziali per tipo valuta:`) and 360 (`VEHICLES S.P.A.`), from earlier
misreadings and named by no row, are removed.
- `FINCANTIERI CANTIERI NAVALI ITALIANI S.p.A.` and `FINCANTIERI S.P.A.`, printed as two
  groups in MEF II, stay one company (171, maintainer 2026-10-22): the first is the former
  name ("Fincantieri – Cantieri Navali Italiani", the operating company from 1983), printed
  on the older licence (26755) alone. `companies.py`'s WARNING on it is expected.

Check round (importers on every table), code fixes, each test-first:
- A line of no value whose label the table's own rule names (`di cui:` under N2, O2, P2's
  total) is a summary line, never more of the total's cell.
- Summaries: `3,43 %)` in one word is a percentage; a line of no value ending in `:` heads
  the lines under it (`Totali parziali per tipo valuta:` over `AED`...), one without a `:`
  is a label's first line and joins the next only (B4 `di cui relativi a trasformazioni ...`).
- A digit tail over a column wall goes to the next cell only when that cell prints nothing
  else (F1 `P/N 100403A2` beside Tipo `01`; H1's CH47, ATR 72, TYPE 26 back in the material).
- Within a unit's box, a list printed over lines closer than the rows, one line of it alone
  (N1 59651's previous licences), is one value; each of E's records prints its own `EUR`.
- A new value of a carried column left of a unit's opener opens the unit (P2 GT2).
- Rebuild (`views.render`): a carried value prints where it, or one left of it, changes.

Left for the maintainer: the multi-year rebuilds (T1, T3, T4, T6, T9, T14.1, T14.2: stored
facts right, `column_def` labels and the printed rebuild wrong); a value printed again atop
a page (N1, O1) is not rebuilt, the database not telling printed from carried.

## 2026-10-31 The open points of the 2025 import, decided by the maintainer

Chosen on the review page (one choice per point, from the source pages and the figures):
- **Rounding, not an error**: T12, T13 (totals one unit off their rows), B1, B7 (3 cents),
  MEF REL/SALDI (10 cents). Kept as printed; the check's status is ROUNDING
  (`lib/data/known.tsv`, keyed on the printed figure).
- **Error in the print**: T16 (LGP total 54,01 over its rows, so the grand total disagrees
  with the column totals). Kept as printed; status PRINT (`known.tsv`).
- **Amounts counted but not printed** stay FAIL, kept as printed: LEAT's doubled customs
  value (C1, E: a line printed with empty boxes on 01/07/2025), E's five operator subtotals
  over their printed lines (CALZONI, BERETTA, GE AVIO, LEONARDO, O.M.A.), E's partial total
  with no currency (1.552.753,27, no printed amount behind it). Nothing is derived.
- **MEF bank tables (AA, BB, CC, DD)**: `cab` stays the intermediary's branch; a new
  `agenzia_cab` holds the CAB printed in Agenzia/Sportello (p273: 01600 and 01612).
- **Multi-year layouts** (T1, T3, T4, T6, T9, T14.1, T14.2): no as-printed view
  (`Spec.printed_view`, `view_def.printed_view`); the explorer shows their rows only, and
  `column_def` gives one line per SQL column with its agreed label, years named.
- **Accepted as they are**: a carried value printed again atop a page (N1, O1) is not
  rebuilt; O1's four `di cui` labels split between two columns.

## 2026-12-25 Review stop C: passed on the agents' checks, with the doubts listed

- **The sampled tables are judged by the agents, not by a person.** Comparing 12 tables
  row by row with their pages is not a person's job (maintainer). Every table already has a
  `table-importer` verdict on its current content (`import_queue.py`: the content hash of
  the rows and checks it judged), and the importer eval catches 12 of 12 broken tables with
  no false alarm on 10 good ones. Stop C passes on those verdicts. The page
  (`tools/extract_review.py`) now asks a person only what an agent cannot settle.
- **`di cui:` under a total lists its parts** (maintainer): under MAE N1, N2, O1, O2, P1,
  P2's `Totale complessivo`, the lines Esportazioni / Importazioni definitive / temporanee
  add up to it, column by column. `totals.tsv` rule `parts of total`, checked on the
  `di cui:` line; 18 checks, all PASS or ROUNDING (a cent). The `di cui` lines of the other
  MAE tables (B1-B3, C2, F2, G1, H2: `di cui relativi a ...`) are a share, not a partition,
  and stay UNCHECKED.
- **`€ -` is 0** (maintainer): a dash under its currency sign is read as any dash, no
  reading issue; counted 0 in a sum. A `di cui:` label printed in a value column is a label.
- **Kept, with the doubt stated**:
  - MAE C1 p797: three material names with characters the font does not name (`Â€Œ`,
    `` around HARPAX SMALL / MINI): stored as printed, `undecoded` (maintainer: OK).
  - MEF GG p366: `REPUBBLICA DEL MONTENEGR`, cut at the page foot, stored as printed; its
    group closes on `REPUBBLICA DEL MONTENEGRO Totale` (`carry` issue). Not answered.
  - The figures that do not add up (C1, E: FAIL; T16: PRINT) as decided on 2026-10-31.
    Not answered again.
  - What the agents can miss: the eval measures the kinds of breakage it seeds (shifted,
    dropped, merged, misread rows, wrong totals); a defect of another kind on a page no
    check covers would pass.
- **The agents' verdicts are kept in git** (maintainer, 2026-12-25): `Out/<year>/import/`
  is regenerable, its verdicts are not (an agent per table). `import_queue.py` writes
  `Out/<year>/import-verdicts.tsv` (table, content hash judged, verdict, kind, cause); a
  table folder with no verdict takes it back from there while its content is the one judged.
  One file instead of the folders' 460.

## 2026-12-25 Explorer: example questions in the SQL view

- **Ten questions on 2025, written as queries** (`queries/2025.sql`, maintainer): where the
  licences go, licensed against exported against paid, one company in the three sources,
  concentration, weapons and munitions outside EU/NATO, the banks, where the money comes
  from, a country profile, the intergovernmental programmes. They show what no single table
  of the report shows: MAE, Dogane and MEF side by side, joined by `id_ditta`.
- **One file, loaded into the site's database** (`build_site.py` → `esempio`): the SQL view
  lists them as "Domande" and shows the text of the one in the editor. Each is run at build
  time; a failing one refuses the build, so the site never lists a broken question.
- **What the queries assume**: MEF rows printing no country take it from the row opening
  their authorisation (`riga_autorizzazione`; 2,2 of 6 billion would have none);
  "outside EU/NATO" is B4's own area plus the United States and Canada by name; the Dogane
  area codes 1-3 are not used, the report prints no legend for them.

## 2026-12-30 Explorer: charts are not listed

- **The five charts** (`none` in `columns.tsv`) are left out of the site's `catalogo`
  (maintainer, 2026-12-30: listed without rows, the site looked incomplete). The pipeline's
  `tablesindex` keeps them.
- **With every listed table read**, the Tabelle view drops the "solo le tabelle già estratte"
  switch and the "N delle M" wording; both come back for a year partly imported.

## 2026-12-30 Nations: one id for every spelling

- **The same nation is printed in several ways** (`STATI UNITI D'AMERICA`, `Stati Uniti
  d'America`, `STATI UNITI`, `USA`; maintainer: a nations table, one id, every spelling).
  As for companies: `lib/data/countries.tsv` (id, name) and `country-names.tsv` (printed
  spelling, id), in the database `country` and `country_name`; every table printing a
  nation has `id_nazione` (Difesa 4, a list: `id_nazioni`). The printed columns are
  unchanged. A spelling with no line is NULL with an `extract_issue` (`country`), never
  matched by likeness: a new edition adds its lines by hand.
- **Chosen here, open to the maintainer**: groups (`PAESI NATO`, `TUTTI I PAESI NATO`,
  N1's `(vuoto)`) are no nation, no id. Hong Kong, Taiwan and Guyana francese are entries
  of their own, as printed. `Spagna (escluse XC XL)` (Dogane) is Spagna. A row printing no
  nation takes that of the row opening its unit (MEF EE, EE1, FF, FF1, II, II1, JJ, JJ1;
  MAE B6, B7), so a sum by `id_nazione` is not short of the continuation lines.
- **Checked**: every column of the previous 2025 database is unchanged; no printed nation
  lacks an id but the groups; nation by nation MAE B1 = B4, G1 = G2, MEF AA1 = EE,
  BB1 = EE1, CC1 = FF, DD1 = FF1, GG = II, GG1 = II1, HH = JJ, HH1 = JJ1.
- **B1 = B6 + B7**, nation by nation, licences and euros to the cent (investigated
  2026-12-30): B7 lists licences outside cooperation programmes, B6 those within (their
  captions), so B7 alone is short of B1 for 11 nations. Not a discrepancy.
- **B1 and Dogane M2** (83 nations in both; 11 of them only by id, spelt differently): M2
  is what left in 2025, B1 what was licensed in 2025. 7 nations are in M2 only, 4 in B1
  only; none is another spelling.
- **The importers' verdicts** are of the rows before the new column: not repeated here.
- **Explorer**: table pages show the nation's name beside the printed one; examples 3, 6
  and 9 join by id (same answers). No page of its own for nations (maintainer, 2026-12-30);
  their spellings are in `country_name`, read in the SQL view.

## 2026-12-30 MCP server: a local version first

- **Built for local use, in `mcp_server/`** (maintainer: "Build it for local use and test it"), as
  `plan.md` Phase 4 foresaw; the line of `CLAUDE.md` that kept the query server out is changed.
  A public address waits for the results of the question set.
- **One dependency, `mcp`** (the protocol's own Python SDK), used by the server and its tests only.
- **SQLite itself refuses what is not a SELECT** (an authorizer on a read-only connection), not a
  reading of the SQL text: a write hidden in a comment or a CTE is refused the same way.
- **Warnings are computed from what the database already holds**: `column_def.sum_sql` (A1 `euro`:
  385 M against 7,72 bn), `riga_autorizzazione` (MEF II, Israel: 6,3 M against 13,5 M, the
  country being printed once per authorisation), `check_result` (printed totals that do not add up).
- **Queries are not logged** (M7 stays open: retention policy).
- **Drafts for the maintainer to correct**: `mcp_server/descrizioni.tsv` (22 tables), written from
  the printed titles, this file and the 2025 data, not checked on the report's pages; and 30
  questions (`tests/evals/questions-2025.tsv`). The acceptable error rate is not set.

## 2026-12-30 MCP server: three more warnings

- **`PAESI NATO`, extensions, mixed causali** are now said by the server with the result, not
  only in `descrizioni.tsv`. They are read from the database: the label in the rows, `PROROGHE`
  in the printed title, a causale column that holds `Importo Transazione`. No list of tables.
- **A warning, never a refusal**: the figures are unchanged. Explorer example 1 ranks
  destinations as B1 prints them, `PAESI NATO` among them, and keeps that warning.
- **Not caught**: global licences (MAE N, O, P) read beside extensions, whose titles do not
  say export or import; a country count made without `count(DISTINCT ...)`.

## 2026-12-30 Amounts in live answers are checked by the Stop hook

- **`guard.py stop` sends back an answer** that links report pages and states an amount that no
  armtrace query of the conversation returned, using the eval's own `unsupported`. The person's
  own figures are not flagged. Sent back up to 3 times (`SEND_BACKS`), link or no link; then the
  person gets a warning on screen (maintainer: it must not pass the second time). The hook
  runs after the answer is shown: it has it corrected, it cannot hide it.
- **In Claude Code in this repository only**: an MCP server never sees the answer, so another
  client has the instructions and nothing else.
- **Not caught**: counts and percentages (only amounts of money are read), an answer with no
  link to a report, figures returned to a subagent.

## 2026-12-30 MCP: linking licences to Customs rows

- **Fourth tool, `collega`** (MAE A1 against Dogane M, one company): grades agreed with the
  maintainer, none "certain", as no licence number is printed in both. forte: same amount and
  currency, same material text; probabile: same amount, one text the cut start (20 characters
  or more) of the other; debole: only the amount or only the text. Compared as words, so case
  and punctuation do not count.
- **2025 rows**: 1631 forte, 191 probabile, 1416 debole, 3007 none, of 6245. Not checked on the
  pages. Licences of earlier years are not in the database.
- **Work never passes customs** (maintainer): a licence that includes it is used up with less
  in Customs than authorised. `collega` flags the items whose amount covers a SERVIZI item
  (`mae_a1.tipo` 03; the four codes' quantities equal Tabella 12's), and the instructions say
  that a lower export does not mean an open licence. Work written only in the description of
  another type (4 rows of type 01 say SERVIZI) is not flagged.
- **Banks left out**: MEF prints no material; A1 and M print no country. Company and amount only.

## 2026-12-31 Licences and countries, a one-off analysis

- **Asked** (maintainer): put MAE A1's licences (company, no country) together with the
  countries (B7: no company), with a degree. A one-off TSV; explorer and MCP server
  unchanged; where undecided, list the possible countries and choose none.
  `tools/licence_countries.py 2025` → `Out/2025/autorizzazioni-paese.tsv` (not in git).
- **Witnesses**: the totals by country (B7; B6 for cooperation), where one group of at most
  four licences alone makes number, sum and categories; MEF II's payments by company, with
  licence number and country. Customs added beside, with `collega`'s degrees.
- **Result 2025**, 2576 licences: forte 311, probabile 58, debole 46, not determined 2161.
  Forte: two witnesses, or one that is rarely a coincidence.
- **Measured**: totals alone against MEF agree 15 of 16 (B7 11 of 12, B6 4 of 4), a small
  sample. A part payment names the right licence 7 times in 11 (exact payments cut in half),
  so it is graded debole. 4 exact payments name a country without the category (refused):
  an equal amount alone is sometimes a coincidence.
- **A country cannot receive more than it prints**: 6 links withdrawn (Arabia Saudita,
  Slovenia).
- **Limits**: licences valued only for customs (439) do not count in the totals; countries
  with many licences cannot be solved by sums; MEF's end user is not proved to be A1's
  country of destination; licences of earlier years are not in the database.

## 2026-12-31 MCP server: nations by id

- **Asked** (maintainer): join the server to the `country` table. `cerca` gives a nation's
  id, every printed spelling and the columns carrying the id; the instructions, the
  descriptions and the unfilled-country warning say to filter and join by `id_nazione`.
- A spelling of the same nation (`Kenia`) is now a certain match, not a "similar name".
- `tools/licence_countries.py` matches B7, B6 and MEF II by `id_nazione` too, and `--paese`
  takes any printed spelling (maintainer, 2026-12-31). Its rows keep B7's names; on 2025
  the output is byte for byte the same.

## 2026-12-31 company_name: the spellings in the database

- **Asked** (maintainer): see a company's spellings. `company_name(name, id)`, as
  `country_name`, from `lib/data/company-names.tsv`, for the companies the year names;
  `cerca` returns them and finds a company by any.
- **In the year's database only**, not in one table's own: a table's verdict is tied to
  its dump, and no table's rows changed, so none is judged again.

## 2026-12-31 — a few cents' difference is accepted

Maintainer: "quando ci sono pochi centesimi di differenza, accettiamo senza segnalare", then "anzi segnala, ma fai passare". An amount that differs from the sum of its rows by at most 0.10 is `ROUNDING` (before: 0.02): it passes, no question, and stays flagged (`check_result`, review page, importer evidence). The 0.10 is our reading of "pochi centesimi": the largest case seen was 7 cents (2024 MAE C1). Figures up to 100 (percentages) keep 0.02.

## 2026-12-31 — 2024 imported into SQL

Maintainer's goal: "importare il 2024 nel db". The split of the 2024 reports was copied from the main checkout, not redone.

- **OCR for the scanned pages** (maintainer: "Sì, OCR"), an exception to "OCR is out of scope" (above): two Dogane pages of 2024 have no text layer. Read by `lib/ocr.py`, text kept in git under `Out/ocr/`, corrections in `lib/data/ocr-fixes.tsv`.
- **Columns and header labels** of 2024's variants approved by the maintainer; DOG/A1C89/P, P1, P2 columns added; MAE/T4's count column is `n_paesi_destinatari` (both years).
- **Companies**: the proposal was checked pair by pair on the web and in the maintainer's register, then applied as approved ("Sì, applica").
- **Two years in one database**: the example queries of `queries/2025.sql` filter `year = 2025`; the MCP test database holds 2025 only.
- **As-printed view**: `view_def.repeats` for a table that prints its values again on every row (2024 MEF UE, GG, HH); `view_def.openers` for a number that opens a unit (MAE N1 licence), after which what follows is printed again.
- **MAE N1 `Licenze precedenti`** are gathered on the licence's first row (both years).

## 2026-12-31 — 2024 print discrepancies

Maintainer: "tenere i valori come sono ora nel database, annotando la discrepanza, e correggere H2". Values kept: MAE T14.1 percentages, MAE N1 shipment count, Difesa 3A totals (the sum of rows 47-137, not rows 1, 6, 7 dated 2024) and 3B row 227 are `PRINT` in `lib/data/known.tsv`; MAE B4's clipped `MONTENEGRO` and MAE H1/H2's `34,12 %` (the page shows 4,12) keep the PDF's text, noted in `mcp_server/descrizioni.tsv`.

## 2027-01-01 — Licences and countries across years

- **Asked** (maintainer): the reconstruction over more than one year.
  `tools/licence_countries.py 2024 2025` writes one TSV per year.
- **Totals stay per year** (B7, B6 of the licence's year). **Payments and Customs are matched
  against the licences of all years together**: a payment or export of year P can be of a
  licence of year P or earlier, never under a licence number of a later year's applications.
  An amount that licences of two years could have received links neither.
- **First number of a year's applications**: 2024 94000 (exact payments go from 8 to 24 per
  500 numbers there), 2025 99000. A new year needs its line in `NEW_NUMBER`.
- **Amounts of two years under one number** are also tried added together (instalments).
- **One number per licence**: where two numbers could only part-pay the same licence, neither
  is linked.
- **Measured**: totals alone against MEF agree 40 of 42 over both years (2025 alone: 15 of 16
  before). 2025's degrees: forte 314 (was 311), probabile 54 (58), debole 45 (46), not
  determined 2163 (2161). The part-payment figure (7 of 11) was not measured again.
- **Quantities** (maintainer): per material, authorised goods (A1 type 01) beside the linked M
  rows' quantities, and the units of the same contracts counted in neither. No degree uses
  them.
- **First numbers computed and stored** (maintainer): `lib/data/licence-numbers.tsv`. For a
  year not there: payments equal to one licence of the company and to none of an earlier year, counted by 500 numbers; the
  start of the run up to the fullest band with at least a third of it. Gives 94000 and 99000,
  the values chosen by hand. Fewer than 10 in the fullest band, or numbers not rising with
  the years, stop the tool. Every year in the database now takes part. Rule fitted on two
  years only: check the number of each new one.

## 2027-01-01 — Licences: three checks that take links away

- **Asked** (maintainer), after the links to Jamaica and Bosnia turned out to exceed Customs'
  country table ("è sbagliato il collegamento").
- **Exports per country** cannot exceed M2 for that year (M2 adds up to M to the cent, 2024 and
  2025), over the licences of all years. Links other than forte are withdrawn, then all of the
  country's that year, as for the payment totals. The country stays. This drops good links
  beside the wrong one: which is wrong is not told by the total.
- **One MEF number per licence**: of several that each paid its whole value, the one of the
  licence's own year if one only is; otherwise none.
- **`Utilizzo anni precedenti`** above zero: the Customs row is not of a licence of its own year.
- **Next** (maintainer: "accoppiare ai totali per paese è una buona idea"): give licences and
  Customs rows their countries together, against B6/B7 and M2. Not built. Customs' destination
  is not proved to be MAE's or MEF's.

## 2027-01-01 — Licences: refunds

Maintainer: "lo strumento deve considerare anche i pagamenti negativi (rimborsi)". Within a year
MEF II's negative rows were already summed. Across years a refund now takes back from the latest
earlier payments of the same company, number and country (`net_of_refunds`): all given back,
the number links nothing; a part, what is left is a part payment. A refund with no earlier
payment imported takes nothing. The first numbers (`number_of`) still read each year alone.

## 2027-01-01 — Licences: what the totals prove

- **Asked** (maintainer): implement `plan-risolutore.md`, 2023 left out for now; the solver as a
  path of its own, not part of `licence_countries.py`; test the hypothesis that proving first
  leaves the tool less to guess. `ortools` added (asking to build the plan taken as the yes).
- **`tools/licence_proofs.py`** → `Out/<year>/autorizzazioni-certe.tsv` (not in git): `certo` or
  nothing, from B6 and B7 alone. Bounds (a country's number and sum of licences rule a licence
  out) and the numbers of all countries on both; CP-SAT, one licence at a time, on B6 only.
- **The plan's single model is not solvable here**: on B7 (about 2200 licences, 90 countries) no
  solution in 200 s, with counts and sums or counts and categories. So no `probabile` from
  best solutions, and steps 3 (MEF numbers) and 4 (Customs with M2), which enlarge the model,
  are not built.
- **One rigid constraint was wrong**: two 2024 licences of no value carry a category B6 does not
  print for their country. Those are held to one of the categories, and their proof says so.
- **Measured**, 2024 and 2025: 278 certain. The tool alone determines 1062 licences; given the
  proofs (a proven country, and the countries ruled out) 1193: 137 more (127 certain, 10 that
  follow), 6 fewer (withdrawn by the per-country check: Indonesia, Uzbekistan), none changes
  country. Totals alone against MEF: 40 of 42. The 78 of 79 with proofs is
  not a measure: the proofs filter the MEF links that would disagree. Human cases unchanged (no
  imported year has an undoubted one).
- **End user and destination** (asked by the maintainer): licences whose destination the B6/B7
  totals alone fix (bounds and unique groups), against MEF II payments of the same company and
  exact amount, unfiltered: 55 agree, 0 disagree. Two part payments disagree (TEKNE 2024
  Moldavia/Qatar, WASS 2025 Cile/Germania), their link itself uncertain. MEF's end user stays
  a hint, not a rigid constraint.
- **Cost**: CP-SAT leaves 165 B6 licences open at its time limit (a deterministic one, so two
  runs agree) and takes many minutes; `--senza-risolutore` takes seconds and proves 203.
- `licence_countries.py` takes the proofs through an optional argument; without it its rows are
  the same, checked byte for byte.
- **Open**: whether the tool is fed the proofs by default (maintainer).
- **Changed** (maintainer, 2027-01-01, after that cross-check): destination and end user
  coincide, a rigid constraint. `licence_proofs.py` holds each `forte`-linked licence to its
  MEF country (full amount, one licence, number of its own year; part payments left out, as the
  link itself is a guess). A link the totals cannot hold is printed and not used.
- **With it**, 2024 and 2025: 917 certain (278 without), the fed tool determines 1215 (1193
  without, 1062 alone): 157 more, 4 fewer. Most of the new `certo` are links the tool already
  graded `forte`. Refused: 15 exact payments whose country lacks the licence's categories, and
  all 7 links to Ukraine 2024 (B7: 7 licences for 222,107,976.60; linked: 20,798,000.00). The
  totals catch a wrong link only where they clash: a `certo` that rests on MEF is only as sure
  as the amount match.
- **Customs' constraints** (maintainer: "metti i vincoli dello strumento nel risolutore"): a
  country takes no more exports in a year than M2 prints, over `forte` Customs links, Customs'
  destination taken as the licence's. The tool's rules on payments already decide which MEF
  links are `forte`. Not yet measured on the data.
- **Every MEF number is one licence** (maintainer): of the same company and of that year's
  numbers, worth at least what was paid, going to its end user. 100 of 1997 numbers of the
  imported years fit no A1 licence: listed, not forced. Not yet measured on the data.

## 2027-01-01 — Licences: the solver alone, certain associations only

- **Asked** (maintainer: "io toglierei lo strumento lasciando solo il risolutore. servono
  associazioni certe, quelle ipotetiche servono a poco"): `tools/licence_countries.py` and its
  tests removed (in git up to 591e4cb); its readers are `tools/licence_data.py`. The skill, `make
  eval-licences` and the degree hook follow the solver. Degrees: `certo`, `non determinato`.
- **No link by equal amounts**: a payment may be an instalment of a larger licence (maintainer).
  MEF enters only through "every number is one licence, going to its end user"; a licence gets a
  number where no other licence can be that number. Earlier entries' counts rested on the amount
  links and no longer hold.
- **Taken from the old tool**: a group of at most four licences that alone makes what a country
  still lacks is a proof. Exports and quantities are no longer shown: which Customs rows are a
  licence's is not proved (the `forte` Customs links still bound M2).

## 2027-01-01 — 2023 in the database

159 tables, every one judged PASS by `table-importer`; 574 cross-table checks pass. The split
of 2023 was already verified and was used as it stood.

- **Header variants stay in `editions/y2023.py`** (maintainer): `COLUMN_LABELS`,
  `COLUMN_AGAINST`, `TOTALS`, `READERS`, `HALVES`. 2025 is not re-processed for them.
  T5 accepts `Valore in mln €`; T6 has no `pos` column and prints millions (maintainer).
- **Scanned Difesa annexes are read by OCR** (`lib/ocr.py`: `read_grid` for ruled pages,
  `read_text` for the register lists), the text kept in `Out/ocr/2023/`, misreads corrected
  from the page images in `lib/data/ocr-fixes.tsv`.
- **3A of 2023 prints the request number and the country, and no company** (maintainer): two
  columns of its own (`istanza`, `paese` with its id), `societa` empty, `DATA` is the release
  date. `tools/build_site.py` adds an edition's own columns to the merged table, NULL in the
  other years; any other difference between years still refuses the build.
- **Cells cut by the print are kept as printed** (3A rows 26 and 58).
- **Companies** (maintainer): different register numbers mean distinct companies, but a company
  cancelled and registered again keeps one id (Rebel 00715/00902, MED 00804/00915, Metalba
  00689/01047). FIR Elettromeccanica and L.M.A Lavorazione stay apart from their near names;
  so do MTV from Microtecnica, Sirti Digital from Sirti, Avio from GE Avio, Oto Melara from
  the consortium. Selenia = Selenia 2000, a probable error of the print: Selenia closed in 1990.
- **Print errors** recorded in `lib/data/known.tsv`: one unit in T12 p45 and T13 p48 Numero
  totals; T13's categories of 2020 add up to MATERIALI, not to TOTALE.
- **T6's legend** starts just past the verified cut: the reader takes it as the table's note;
  the split PDF does not carry it.
- `tools/companies.py --same` silently ignored a name printed only in another year: fixed.

## 2027-01-01 — An import's reading rules belong to its edition

Maintainer: do not change the common code for a year and do not run the regression; changes go
in `editions/`; report only the exceptional cases that force a general change. The reading rules
written for 2023 are switches now (`lib/rules.py`), off for every year and switched on by
`RULES` in `editions/y2023.py`. Their code stays in `lib/`. The 2023 dump is the same byte for
byte. Still common to every year: the hook itself, `tools/companies.py --same`, and
`tools/build_site.py` merging an edition's own columns.
