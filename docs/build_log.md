# Build log

What has been built, milestone by milestone, with every decision and the reason for it.
Full reasoning and measurements for each decision are in [decisions.md](decisions.md) (D001…);
ideas and open questions are in [next.md](next.md). Update this file at the end of each step.

**Status (2026-12-01):** M0 and M1 done. M2 step 1 (`xbrl_facts`) done; step 2 (section finder) done, with all 96 page ranges confirmed by Harsh. Step 3 (metrics and units): PDF checks done, waiting for three decisions from Harsh.


| Milestone | Scope | Status |
|---|---|---|
| M0 | Scaffold, filing manifest, CI, corpus | ✅ Done |
| M1 | PDF parsing → silver, parser comparison | ✅ Done |
| M2 | XBRL → `xbrl_facts`; LLM extraction → gold, with cache | 🔄 Steps 1–2 of 6 done |
| M3 | Extraction evaluation against XBRL | ⏳ |
| M4 | Chunking, embeddings, hybrid search, reranking, citations | ⏳ |
| M5 | Q&A test set, router, retrieval and answer evaluation | ⏳ |
| M6 | Streamlit UI, README, demo video | ⏳ |

---

## M0 — Scaffold, manifest, corpus (2026-11-13 → 14)

### Built
- **Project skeleton**: `uv` project (Python 3.12), Typer CLI `brsr`, ruff (line length 100;
  rules E, F, I, UP, B), pytest, GitHub Actions CI (`uv sync --locked`, ruff check, ruff format
  --check, pytest). `.env.example` for `GEMINI_API_KEY`; `.gitattributes` forces LF endings.
- **Filing manifest** `data/bronze/manifest.csv` — one row per file: company_id, company_cin,
  name, sector, fy, doc_type (pdf/xbrl), file path, source URL, sha256, download date.
- **`src/brsr/ingest/manifest.py`** — Pydantic `ManifestRow` validates every row;
  `check_manifest` reports duplicates, missing files, missing or mismatched sha256 and files on
  disk that the manifest doesn't list; `fill_hashes` fills empty hashes but never overwrites one.
- **`brsr ingest --check / --fill-hashes`.**
- **Corpus**: 12 companies × FY 2024-25 and FY 2025-26 = 24 PDFs + 24 XBRL. IT: TCS, Infosys,
  Tech Mahindra, Persistent, LTM (formerly LTIMindtree), Coforge. Banks: SBI, Axis, Federal,
  IndusInd, Bank of Baroda, Indian Bank. `brsr ingest --check` → "Manifest OK: 48 file(s)".

### Decisions
| ID | Decision | Reason |
|---|---|---|
| D001 | Commit the manifest (URL + sha256), not the filings | Repo stays small; corpus is rebuildable; sha256 makes a silently changed file fail the check instead of shifting eval results |
| D002 | Key companies by NSE symbol; CIN optional | Nationalised banks have no CIN, and bank XBRL holds placeholder CINs, so a CIN join would silently mismatch. Caveat: symbols change on renames (LTIM → LTM); we use the current symbol |
| D003 | Target FY 2024-25 and FY 2025-26 (brief said 23-24 / 24-25) | FY26 BRSRs were filed by Nov 2026; analysts ask about the latest year first. Boundaries recorded: 5 IT companies consolidated; Coforge and all banks standalone |
| D004 | Keep LTM FY25 Inline XBRL (`.html`) as downloaded | Bronze is raw and its sha256 must match the source; converting is parsing, which belongs in silver where it can be tested |

### Problems and how they were handled
- Wrong files received and excluded: a Fedbank Financial Services BRSR (not Federal Bank), annual-
  report XBRL (`in-ci-ent`, not BRSR), an out-of-scope FY24 file, a one-page SBI stub.
- LTM FY25 XBRL isn't on NSE under the new symbol → used BSE's Inline XBRL (D004).
- NSE blocks scripted downloads; filings were downloaded by hand rather than working around it.

---

## M1 — PDF parsing to silver + parser comparison (2026-11-16 → 24)

Plan approved with three conditions: pin pyarrow and record why; compare on TCS FY25, Axis FY26
and Bank of Baroda FY25 (stop if any XBRL is missing; report Bank of Baroda separately); in the
full run, parse only PDFs present on disk and list missing ones instead of failing.

### Step 1 — Dependencies and storage helpers
- Added deltalake, duckdb, pymupdf, docling and `pyarrow==26.0.1`.
- **`src/brsr/storage/delta.py`**: `replace_partition` overwrites one partition with a predicate
  (creates the table on first write) — this is what makes every stage idempotent; `query` runs
  DuckDB SQL over Delta tables via Arrow datasets.
- **D005 — pin pyarrow exactly.** We build Arrow tables ourselves and DuckDB reads Delta back
  through Arrow, so it's a direct dependency. An unpinned upgrade can change the Arrow → Delta
  type mapping (`string` / `large_string` / `string_view`) and break overwrites with a schema
  mismatch.

### Step 2 — PyMuPDF parser, silver tables, `brsr parse`
- **`parse/records.py`**: parser-neutral `PageRecord`, `TableRecord`, `ParsedDoc`, so both
  parsers write the same silver schema. Each page gets a `devanagari_ratio` (share of Hindi
  letters) to spot bilingual pages later.
- **`parse/pdf_pymupdf.py`**: page text plus `find_tables` (ruling-line strategy).
- **`parse/silver.py`**: three Delta tables partitioned by company_id / fy / parser —
  `pages`, `tables` (cells as JSON plus markdown), `parse_runs` (pages, tables, seconds,
  timestamp). Explicit Arrow schemas. A filing is skipped when the same sha256 + parser_version
  is already in `parse_runs`; `parse_runs` is written last, so a crash mid-filing leaves it
  "not parsed" and it is redone next time.
- **`brsr parse --parser --company --fy --force`**: missing files and files whose hash changed
  are listed, not fatal.
- Finding: PyMuPDF's `Table.extract()` garbles BRSR cells ("20,494.8" → "204948 , ."). Fixed
  by reading each cell's text with `page.get_text(clip=cell)`; the version string carries
  `-cellclip` so output from the old method can't be mistaken for the new.

### Step 3 — Docling parser
- **`parse/pdf_docling.py`**: Docling with OCR off (the PDFs are digital) and TableFormer in
  ACCURATE mode. The converter is built once per process; `warmup()` loads the models before
  timing so per-filing seconds measure parsing only. The options are part of `parser_version`,
  so changing them invalidates silver output.

### Step 4 — Comparison (report: `eval/reports/parser_compare_20261116-192521.md`)
- **`parse/numbers.py`**: reads numbers as filings print them — Indian (1,53,74,95,415) and
  Western grouping; a printed value matches XBRL if equal after rounding XBRL to the printed
  decimals; zero may be printed as Nil, -, NA or 0. Unit-tested.
- **`eval/run_parser_compare.py`**: scores both parsers against each filing's own XBRL on
  (a) recall of XBRL values in the parsed text, (b) Principle 6 energy/emissions rows kept
  intact (label, current year, previous year in separate cells, in order), (c) seconds per
  filing. Stops if any XBRL file is missing or a filing hasn't been parsed by both parsers.

| | Recall | Rows intact | s/filing |
|---|---|---|---|
| TCS + Axis, PyMuPDF | 75/78 (96%) | 10/19 (53%) | 32 |
| TCS + Axis, Docling | 75/78 (96%) | 17/19 (89%) | 290 |
| Bank of Baroda, PyMuPDF | 27/29 (93%) | 6/8 (75%) | 87 |
| Bank of Baroda, Docling | 27/29 (93%) | 6/8 (75%) | 835 |

- Every miss shared by both parsers was checked by hand and is a PDF/XBRL disagreement, not a
  parse error (TCS total off by 1; two Bank of Baroda values off by 0.01; Axis never prints its
  Scope 1 total). Logged in `next.md`.
- The real difference is Axis: its tables have almost no ruling lines, so PyMuPDF merges cells
  (1/8 rows intact) while Docling gets 8/8.
- **D006 — use Docling.** Row integrity is what extraction depends on, and PyMuPDF fails
  silently. Docling costs ~9× the CPU time, but parsing happens once per file version thanks to
  the sha256 + parser_version skip. A PyMuPDF-with-Docling-fallback hybrid is in `next.md`.

### Step 5 — Full corpus parse
- `brsr parse --parser docling` over the 24 manifest PDFs. No files missing or changed. The 3
  comparison filings were already parsed with the same parser version and were skipped.
- **Result:** 24 filings, 1,688 pages, 2,812 tables in silver; 2.08 h of parsing (4.44 s/page;
  model loading excluded). Slowest: SBI FY26 (168 pages, 670 s).
- **Checks:** no duplicate pages or tables; a second run reports "Parsed 0, already up to date
  24" (idempotent); 332 pages have a devanagari_ratio above 0.3 (not a reason to skip them: see D013) and 29 pages are nearly
  empty (< 50 characters, e.g. cover or image pages).
- **Docling warnings to watch in M2:** 4 table structures discarded at the decode limit (text
  kept as a single cell) and 84 warnings about cells that fit no row or column and were dropped.
  Extraction keeps `source_page`, so any wrong value can be traced back to its page.

### After M1 — progress bar for `brsr parse` (2026-11-25)
- `brsr parse` shows a page-weighted progress bar with ETA (Typer's built-in bar, no new
  dependency). Weighted by pages because parse time scales with pages: SBI's 168-page filing
  takes ~5× as long as LTM's 31-page one. Per-filing lines print above the bar.
- `parse_filings` takes a `done(row)` callback, called once per filing whether it was parsed,
  skipped or missing, so the bar always reaches 100%. Tested.
- When output isn't a terminal (logs, CI), the bar is reduced to its label and lines stay clean.

### Other problems fixed in M1
- Ruff B008 on Typer defaults → `Annotated[...]` options.
- DuckDB 2.0 renamed `fetch_arrow_table` → `to_arrow_table`.
- `cell_has_value` matched zero in cells with no numbers at all → now requires a numeric token;
  test added.
- Windows console (cp1252) couldn't print "≥" → eval script reconfigures stdout to UTF-8.

---

## Test and lint status
102 tests pass; `ruff check` and `ruff format --check` are clean (M2 step 2).

---

## Documentation (2026-11-25)
- `README.md`: pipeline command, latest evaluation summary, links to all docs.
- `docs/brief.md`: outcomes recorded inline (parser = Docling, pyarrow in the stack, measured
  Docling run time, boundary question still open); the plan itself is unchanged.
- `docs/next.md`: open questions for M2 — BRSR section detection (Hindi and near-empty pages),
  boundary default, XBRL taxonomy versions and Inline XBRL, Docling table warnings, PDF/XBRL
  disagreements, hybrid parsing.
- `CLAUDE.md`: working rules added — keep this log updated each step; long-running commands
  show a progress bar; `python -m uv` on this laptop.

---

## M2 — XBRL facts and LLM extraction (2026-12-01 → )

Approved plan: (1) `xbrl_facts`, (2) section finder, (3) metrics and units, (4) LLM client,
(5) pilot on 3 filings, (6) full run. Two approvals are still needed along the way: Harsh confirms
the 96 section page ranges before any LLM call, and sees the pilot results before the full run.

### Decisions made with the plan
| ID | Decision | Reason |
|---|---|---|
| D007 | Low-cost Claude API instead of a free tier; start with Haiku 5.5, $3 cap for M2 | The only usable Gemini text model in view allowed 20 requests/day, so 96 calls would take 5+ days. Haiku is estimated at about $0.35 for a full run. Harsh accepted that the project isn't fully free |
| D008 | Store the boundary each filing declares | Defaulting to standalone would drop 5 of the 6 IT companies |
| D009 | Add a request hash to the cache key | Otherwise a changed page range or prompt input would return an old answer |
| D010 | Add gold columns; XBRL never supplies a gold value | Scoring gold against XBRL means nothing if XBRL filled it in |
| D011 | Read "MtCO2e" as tonnes (checked against the PDFs in step 3) | Read as megatonnes, Infosys's Scope 2 would be 38.6 billion tonnes |

`anthropic` added as a dependency; `.env.example`, CLAUDE.md and the brief updated to match.
Not built: the Gemini provider (in `next.md`).

### Step 1 — `xbrl_facts`
- **`parse/xbrl.py`**: reads plain and Inline XBRL into one fact model, keeping each fact's period,
  dimensions, unit, source text and exact converted value. It stops on Inline formats it doesn't
  know, conflicting repeats, and a financial year that doesn't match the manifest.
- **`brsr parse-xbrl`**: loads all 24 files with a progress bar. Missing or changed files are
  listed, not fatal. It shares the manifest, progress-bar and report code with `brsr parse`.
- **D012 — standard-library parser.** `xml.etree` reads all 24 files, so no XBRL dependency is
  needed.
- **Result:** 53,492 facts (30,411 numeric), no duplicates; a second run leaves the same total.
- **Cross-check:** 396 of 405 numeric facts match between LTM's FY 2024-25 Inline file and the
  prior-year values in its FY 2025-26 file. The other 9 aren't parser errors. In 4 of them the PDFs
  show the FY 2025-26 XBRL is wrong, 2 are rounding, and 3 are unconfirmed (none is on the metric
  list). Details in D012; what it means for scoring is in `next.md`.
- **Two traps covered by tests:** without `scale="-2"`, LTM's FY 2024-25 percentages would be 100
  times too big, and its turnover uses Indian digit grouping.

### Step 2 — Section finder (done; page ranges confirmed)
- **`parse/sections.py`**: finds the pages of Section A and Principles 3, 6 and 9 using heading
  order, with BRSR's standard question text as a fallback. It flags ranges that lack the content we
  need. No LLM and no XBRL.
- **`brsr sections`**: stores the ranges in silver `sections` and shows a progress bar. Re-running
  doesn't add duplicates.
- **D013 — rules and whole pages.** Rules are free and easy to trace. Whole pages avoid losing
  values if Docling gets a page's reading order wrong.
- **Result:** all 96 ranges found, 719 pages in total (shared pages count once for each section),
  none flagged. 94 start at a heading; Infosys's two Section A ranges use the question fallback.
- **Problems fixed:**
  - The plan to skip Hindi pages would have removed most of Bank of Baroda FY 2025-26, which prints
    both languages on the same page. The finder never skips a page for containing Hindi.
  - IndusInd does have principle headings, written `P4:`. The planning search had missed them.
  - Principle 9 ended a page early in four filings, so it now includes the page that mentions the
    assurance report.
  - Infosys was flagged only because it writes "differently-abled" with a hyphen.
- **Checks:** 12 unusual pages were checked by eye, with no errors found. Harsh then
  reviewed all 96 on a local page (gitignored `data/scratch/section_review/`) showing each range's
  first and last page, and confirmed them without corrections.
- **Labels:** `eval/gold_labels/section_pages.csv`, taken from the reviewed draft. A test fails if
  the finder's output changes. CI has no parsed corpus, so there it only checks that the label file
  is complete.

### Step 3 — Metrics and units (PDF checks done; three decisions pending)
- **"MtCO2e" means tonnes (D011):** confirmed on the Scope 1 and 2 rows of all 12 filings that use it.
- **Intensities:** the filings divide by revenue from operations, not Section A turnover. Using
  turnover would change the result by more than 2% in 12 of 24 filings, and by up to 31%
  (Infosys FY 2025-26). A search of the four sections didn't find revenue from operations printed
  as an amount.
- **IndusInd FY 2024-25:** prints energy in kJ, but its FY 2025-26 filing prints the same year in GJ.
- **CSR spend:** found in Section A only for LTM, and XBRL has no element for total CSR spend.
- **XBRL scale errors:** turnover or revenue has the wrong scale in 5 filings (in `next.md` for M3).

---

## Side task — LinkedIn parser image (2026-11-25, outside milestones)
- Two-panel HTML of the Axis FY 2025-26 page 32 energy table as stored in silver: PyMuPDF
  (6 of 6 energy rows broken) vs Docling (6 of 6 intact), plus a 200 dpi PNG of the full page.
  Stored cells shown exactly as-is; highlighted rows come from the M1 row check, not by hand.
- Finding: the M1 "1/8 vs 8/8" Axis result is filing-wide (three tables on pp. 32, 34, 38);
  page 32 holds 6 of the 8 rows. Silver stores no table bounding box, so no crop.
- No pipeline code changed, nothing reparsed. Outputs and the script are in the gitignored
  `data/scratch/linkedin/`.
