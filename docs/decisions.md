# Decisions

One entry per design choice: context, options, choice, and why. Include measured numbers when options were compared.

---

## D001 — Version the manifest, not the filings (M0, 2026-11-13)

**Context.** Filings are downloaded by hand from NSE/BSE. `data/bronze/manifest.csv` is the source of truth for what's in the corpus, but the PDFs and XBRL files are large and freely re-downloadable.

**Options.**
1. Commit the filings to git (or Git LFS).
2. Commit nothing under `data/`.
3. Commit only the manifest, with a source URL and sha256 per file.

**Choice.** Option 3. `.gitignore` excludes `data/**` except `data/bronze/manifest.csv`.

**Why.** The repo stays small, and anyone can rebuild the corpus from the URLs. The sha256 makes the corpus reproducible: `brsr ingest --check` fails if a file is missing, unlisted, or has changed since it was recorded, so a silently re-downloaded filing can't shift evaluation results. `--fill-hashes` never overwrites an existing hash, so a mismatch has to be investigated rather than papered over.

---

## D002 — Key companies by NSE symbol, not CIN (M0, 2026-11-13)

**Context.** The brief keyed companies by CIN. Bank of Baroda and Indian Bank are nationalised banks, constituted by statute rather than registered under the Companies Act, so their BRSRs state the CIN as "Not Applicable". (The Indian Bank PDF does contain a CIN, but it belongs to its share registrar, which is the kind of mistake a regex-based extractor would make.)

**Options.**
1. Keep CIN and invent a placeholder for the two banks.
2. Key by NSE symbol and keep CIN as an optional column.
3. Key by ISIN.

**Choice.** Option 2. `company_id` is the NSE symbol (`TCS`, `INFY`, `BANKBARODA`); `company_cin` is empty when the filing says "Not Applicable".

**Why.** Every company in scope is listed on NSE, so the symbol always exists and is unique. It's also what an analyst types, and what NSE's XBRL listing is filtered by. A made-up CIN would be a fabricated value in a project whose whole point is traceability. ISIN works too but is unreadable in a query.

**Evidence from the XBRL (2026-11-14).** The BRSR XBRL files confirm that CIN is unreliable for these banks: the "CIN" fields hold placeholders such as `X00000XX0000XXX000000` (Indian Bank FY25), `A00000AA0000AAA000000` (SBI) and well-formed but fictitious values like `L01234KA2023PTC567891` (Bank of Baroda). Code that joined on CIN would silently mismatch. `NSESymbol` is a fact in the FY 2025-26 taxonomy, which also makes the symbol the natural join key with XBRL.

**Caveat: symbols change on renames.** LTIMindtree became LTM Limited in FY 2025-26 and its NSE symbol changed from `LTIM` to `LTM`. We use the *current* symbol for both years, and the manifest keeps each filing's own `company_name`.

---

## D003 — Target FY 2024-25 and FY 2025-26 (M0, 2026-11-13)

**Context.** The brief said FY 2023-24 and FY 2024-25. By November 2026 the FY 2025-26 BRSRs have been filed (May–August 2026).

**Choice.** Use FY 2024-25 and FY 2025-26: the two most recent years.

**Why.** An analyst would ask about the latest filing first. Year-on-year questions still need exactly two years.

**Corpus (updated 2026-11-14).** Complete: 12 companies × 2 years, 24 PDFs and 24 XBRL files (one Inline XBRL, see D004). IT: TCS, Infosys, Tech Mahindra, Persistent, LTM (formerly LTIMindtree), Coforge. Banks: SBI, Axis, Federal, IndusInd, Bank of Baroda, Indian Bank. Boundary: TCS, Infosys, Tech Mahindra, Persistent and LTM report consolidated; Coforge and all banks report standalone.

---

## D004 — Keep Inline XBRL as downloaded (M0, 2026-11-14)

**Context.** LTIMindtree's FY 2024-25 BRSR XBRL isn't on NSE under the new `LTM` symbol, and BSE offers it only as Inline XBRL (`.html`): the same `in-capmkt` facts embedded in XHTML. The other 23 XBRL files are plain `.xml` instances.

**Options.** (1) Convert it to a plain `.xml` instance before storing it in bronze. (2) Store the `.html` file unchanged and parse both formats into the same `xbrl_facts` table.

**Choice.** Option 2. The manifest accepts `.xml` or `.html` for `doc_type = xbrl`.

**Why.** Bronze is raw and immutable: its sha256 must match what the exchange served. The conversion is parsing, so it belongs in the silver step, where it can be tested. Cross-check: this file's Scope 1 (1,542 tCO2e) and Scope 2 (18,239 tCO2e) match the prior-year values in LTM's FY 2025-26 XBRL exactly.

---

## D005 — Add pyarrow, pinned to an exact version (M1, 2026-11-16)

**Context.** Silver and gold are Delta tables written with `deltalake` and queried with DuckDB. Both libraries exchange data as Arrow tables. `pyarrow` was not in the brief's stack.

**Options.** (1) Rely on whatever Arrow implementation `deltalake` pulls in transitively. (2) Add `pyarrow` as a direct dependency with a range. (3) Add it pinned to one version.

**Choice.** Option 3: `pyarrow==26.0.1`.

**Why.** We build Arrow tables ourselves before writing to Delta, and DuckDB reads Delta back through Arrow, so `pyarrow` is a direct dependency, not an incidental one. Pinning it exactly keeps the Arrow-to-Delta type mapping stable between runs (e.g. `string` vs `large_string` vs `string_view`). A silent change there alters the Delta table schema and makes a later overwrite fail with a schema mismatch, or worse, makes two runs produce different files. Upgrades will be deliberate: bump the pin, rerun the tests and one parse, and commit.

---

## D006 — Parse PDFs with Docling (M1, 2026-11-24)

**Context.** M2 extracts metrics from the PDFs, mostly from tables (Principle 6 energy, emissions, water, waste). The parser must keep each table row's label, current-year value and previous-year value in separate cells of one row. A merged or shifted row puts a value under the wrong label with no error raised.

**Options.** (1) PyMuPDF `find_tables` (ruling-line detection). (2) Docling with TableFormer (ACCURATE mode), OCR off since the PDFs are digital. (3) PyMuPDF with a Docling fallback for tables without grid lines (not built).

**Method.** Three filings, scored against their own XBRL: TCS FY 2024-25 and Axis FY 2025-26 together, and Bank of Baroda FY 2024-25 separately (its Hindi/English pages would skew the averages). (a) Recall: share of distinct XBRL values (≥ 3 significant digits, current and previous year) found in the parsed text after normalising Indian/Western digit grouping and allowing rounding to the printed decimals. (b) Row integrity: Principle 6 rows where a label cell is followed by the current-year and then the previous-year value, each in its own cell. (c) Wall-clock seconds per filing on a laptop CPU, model loading excluded (`warmup()`). Report: `eval/reports/parser_compare_20261116-192521.md`.

| | Recall | Rows intact | s/filing | s/page |
|---|---|---|---|---|
| TCS + Axis, PyMuPDF | 75/78 (96%) | 10/19 (53%) | 31.9 | 0.72 |
| TCS + Axis, Docling | 75/78 (96%) | 17/19 (89%) | 289.9 | 6.51 |
| Bank of Baroda, PyMuPDF | 27/29 (93%) | 6/8 (75%) | 87.0 | 0.46 |
| Bank of Baroda, Docling | 27/29 (93%) | 6/8 (75%) | 834.8 | 4.46 |

Every miss shared by both parsers was checked by hand and is a PDF/XBRL disagreement, not a parse error (TCS total energy off by 1; two Bank of Baroda values off by 0.01; Axis never prints its Scope 1 total — see `docs/next.md`). Excluding those, both parsers find every value and keep every TCS and Bank of Baroda row intact. The gap is Axis: its tables have almost no ruling lines, so PyMuPDF merges cells (1/8 rows intact) while Docling gets 8/8.

**Choice.** Option 2, Docling, `docling-2.150.1-noocr-tableformer-accurate`.

**Why.** Row integrity is what extraction depends on, and PyMuPDF fails silently on line-less tables. Docling costs ~9× the CPU time, but parsing is a one-off: silver output is keyed by file sha256 + parser version, so unchanged filings are never reparsed. Option 3 would be faster but needs a reliable "has no grid lines" test that we haven't measured; noted in `next.md`.

**Findings along the way.** PyMuPDF's `Table.extract()` garbles BRSR cells ("20,494.8" → "204948 , ."); reading each cell with `page.get_text(clip=cell)` fixes it, and the version string carries `-cellclip`. Docling logs occasional dropped cells and discarded table structures on Bank of Baroda; M2 extraction must keep `source_page` so those can be traced. The parser options are part of `parser_version`, so changing them invalidates silver output.

---

## D007 — Low-cost Claude API instead of a free-tier LLM (M2, 2026-12-01)

**Context.** The brief required free-tier LLMs, with Gemini as the default. In the part of the AI Studio limits page we saw, the only usable text model (Gemini 4 Hydrogen) allowed 20 requests a day. The Flash and Flash-Lite text rows weren't in view. M2 needs 96 calls (24 filings × 4 sections), so 20 a day means at least 5 days before retries or prompt changes, with 10 days to the ship date. Harsh bought $5 of Anthropic credit and accepted that the project need not be fully free.

**Options.** Estimates for 96 calls, assuming about 20K input and 3K output tokens each (including thinking), with no retries. Prices are from Anthropic reference material dated 2026-11-03.

| Option | Estimated cost | Limit |
|---|---|---|
| Gemini 4 Hydrogen, free tier | $0 | 20 requests/day: at least 5 days |
| **Claude Haiku 5.5** ($0.10 / $0.50 per 1M input / output tokens, prompts up to 100K tokens) | about $0.35 | credit balance |
| Claude Sonnet 5.5 ($2 / $10) | about $6.70 | over the $5 balance |
| Claude Opus 5.5 ($4 / $20) | about $13.40 | over the $5 balance |

**Choice.** Claude through the official `anthropic` SDK, starting with Haiku 5.5. The pilot runs the same 12 calls on Haiku and Sonnet. It compares valid output, values found on the cited page, and metrics found, but not XBRL accuracy, so the M3 baseline isn't tuned on its own answer key. Only the Claude provider is built in M2.

**Cost control.** The client logs the cost of every call and keeps a running total across runs. Before each call it works out the most that call could cost, and stops if that could take the total past $3, retries included.

**Trade-off.** The project is no longer free to run from scratch. Re-running from the saved cache still makes no calls and costs nothing. Haiku's accuracy on these tables hasn't been measured yet, and the costs above are estimates; the pilot will replace them.

---

## D008 — Store the boundary each filing declares (M2, 2026-12-01)

**Context.** The brief planned to extract standalone and consolidated figures and default comparisons to standalone. Each of the 23 plain XBRL files declares one basis. TCS, Infosys, Tech Mahindra, Persistent and LTM report consolidated; Coforge and all six banks report standalone (D003).

**Options.** (1) Default to standalone, which drops five of the six IT companies. (2) Extract both, although filings declare one. (3) Store the declared basis and show it.

**Choice.** Option 3: one boundary per filing, read from its PDF. Comparisons show the basis and warn when it's mixed.

**Why.** It keeps all 12 companies and doesn't hide the mismatch. Bank comparisons are like for like; IT comparisons that include Coforge are mixed and get the warning.

---

## D009 — Add a request hash to the LLM cache key (M2, 2026-12-01)

**Context.** The cache key was (file hash, section, prompt_version, model). The file hash covers the PDF, not the text we send. If the section finder's page range or the text clean-up changes, the key stays the same and the old answer comes back.

**Options.** (1) Keep the four parts and bump `prompt_version` by hand after any input change. (2) Add a hash of the full request: prompt, input text, output schema and settings.

**Choice.** Option 2.

**Why.** Option 1 fails silently when someone forgets. With the hash, any change to the request misses the cache, and an unchanged request still makes no new call. The four readable parts stay in the key so entries are easy to trace.

---

## D010 — Gold columns, and XBRL stays out of gold values (M2, 2026-12-01)

**Context.** The brief's gold table has nowhere to put text values or the pages behind a calculated value. It also allows `xbrl` as a method, while CLAUDE.md says XBRL is the answer key and not an input to extraction.

**Choice.**
- Add `value_text` for text metrics such as the assurance provider.
- Add `input_pages`, and the method `derived`, for calculated values. Their `source_page` is the numerator's page.
- `confidence` is a rule score: 1.0 if the value is in a stored table cell on the cited page, 0.7 if it's only in the page text. It isn't a probability, and it isn't the model's own estimate.
- A value that isn't on the cited page is logged and doesn't reach gold.
- M2 writes only `llm` and `derived` rows. M3 can record whether a row matches XBRL, but never replaces its value.

**Why.** If XBRL supplied gold values, scoring gold against XBRL would mean nothing. The page check catches invented values. It can't catch a real number taken from the wrong row or the previous-year column, so M3 counts those separately.

---

## D011 — Read "MtCO2e" as tonnes (M2, 2026-12-01; checked against the PDFs)

**Context.** 13 of the 23 plain XBRL files use the unit `MtCO2e`, and 13 use `tCO2e` (some files define both). `MtCO2e` usually means megatonnes, but Infosys reports FY 2024-25 Scope 2 as 38,586 `MtCO2e`. Read as megatonnes, that's 38.6 billion tonnes.

**Choice.** Treat `MtCO2e` as metric tonnes for this corpus. Keep `unit_raw` as printed, and flag the affected rows.

**PDF check.** 12 filings report Scope 1 or Scope 2 in `MtCO2e` in XBRL: Bank of Baroda FY 2025-26, SBI FY 2025-26, and both years for Coforge, Federal Bank, Infosys, LTM and Tech Mahindra. In all 12, the PDF prints the Scope 1 and 2 totals as "Metric tonnes of CO2 equivalent", "Metric tonnes of CO2e equivalent" or "MT of CO2 equivalent". Outside this corpus, the rule could be wrong by a factor of a million, so the flag stays.

---

## D012 — One XBRL fact table, read with Python's standard library (M2, 2026-12-01)

**Context.** The corpus has 23 plain XBRL files across three taxonomy versions, plus one Inline XBRL file (D004). Inline XBRL stores the displayed text and the rules for converting it: LTM's FY 2024-25 turnover is `3,80,08,10,09,632`, and a turnover rate is `14.06` with `scale="-2"`. Plain files store the same kind of rate as a fraction, such as `0.1339`.

**Options.** (1) Use a full XBRL processor such as Arelle: it validates against the taxonomy, but it's a large new dependency. (2) Use `lxml`, which isn't in the stack. (3) Use `xml.etree` from the standard library.

**Choice.** Option 3. It reads all 24 files. We need facts, periods, dimensions and units, not taxonomy validation.

**Rules.**
- `xbrl_facts` has one row per element, context and unit. It keeps the source text (`value_raw`), the exact converted value (`value`) and a float for queries (`value_num`).
- Units are stored by what they measure (`GJ`, `GJ/INR`), not by the file's own unit ID.
- Only the Inline formats found in the corpus are supported. An unknown format, sign, continuation, fraction or tuple is an error, because a guess could change a value without anyone noticing.
- Exact repeats collapse into one row. Repeats with different values are an error.
- The file's financial-year end must match the manifest. This catches a filing saved under the wrong year, but not one from the wrong company.
- Files load in seconds, so every run replaces each partition instead of skipping unchanged files.

**Result.** 53,492 facts from 24 files (30,411 numeric), with no duplicates. That's 51,221 plain facts plus 2,271 Inline facts (2,278 tags minus 7 exact repeats). A second run leaves the same 53,492 rows.

**Cross-check.** LTM's FY 2024-25 Inline values were compared with the prior-year values in its FY 2025-26 plain file. Of 405 shared numeric facts, 396 match (164 of the 173 that aren't zero in the FY 2024-25 file). The stored values for the other 9 match their source tags:
- **3 intensities:** both PDFs print the FY 2024-25 file's values (14.26, 2.86 and 0.022), but the FY 2025-26 XBRL has 13.81, 2.88 and 0.02162.
- **2 revenue facts:** FY 2025-26 is rounded to the nearest million.
- **1 water-stress intensity:** the FY 2025-26 XBRL says 9.52 kL per INR; both PDFs print 9.52 kL per crore.
- **3 unconfirmed:** accounts payable, procurement cost, and a water-stress figure under a waste-intensity element. None is on the metric list.

**What this means for M3.** XBRL is a strong answer key but not a perfect one. Prior-year values can disagree with the filing's own PDF, and intensity units can be wrong. See `next.md`.

---

## D013 — Find sections with rules, and keep whole pages (M2, 2026-12-01; page ranges confirmed)

**Context.** Each LLM call needs the pages of one section: Section A, or Principle 3, 6 or 9. The filings differ. Some have contents pages, policy lists and assurance tables that repeat the headings. Bank of Baroda and Indian Bank include Hindi. IndusInd writes `P4:` instead of `Principle 4:`. Infosys puts its Section A heading in a table. Bank of Baroda FY 2025-26 has no detectable Principle 5 heading.

**Options.** (1) Ask an LLM to find the sections: it costs money, and errors are hard to trace. (2) Use the first matching heading, which picks up contents pages and policy lists. (3) Use heading rules that rely on document order, with standard BRSR question text as a fallback.

**Choice.** Option 3, in `parse/sections.py`. It doesn't use an LLM or XBRL.
- Start from the last "Section C" heading outside a table. Section B is the last one before it, and Section A the last one before that. Principles 1–9 must then follow Section C in order.
- If a heading is missing, use the section's first standard question.
- A range includes the page where the next section starts. Principle 9 ends on the first page that mentions the assurance report, or at the end of the file.
- A range is flagged if content we need is missing, such as Scope 1 in Principle 6. Flagged ranges are kept for review.

**Why whole pages.** Cutting at a heading could lose values if Docling gets a page's reading order wrong. The cost is some text from the neighbouring section. Prompts will name the metrics they want, and every value needs a source page.

**Corrected: don't skip pages by their share of Hindi.** The M2 plan was to skip Hindi copies, and `next.md` suggested skipping the 332 pages with `devanagari_ratio` above 0.3. Of those, 116 are in Bank of Baroda FY 2025-26, which prints Hindi and English on the same page, including page 113, where its energy table starts. The finder removes Hindi characters when matching headings but never skips a page for containing Hindi. The separate Hindi copies, in Bank of Baroda FY 2024-25 and both Indian Bank filings, are left out because the English headings appear only in the English copies.

**Corrected: Principle 9's last page.** The first version ended one page before the assurance match. That dropped a page of Principle 9 questions in four filings: SBI FY 2025-26, Coforge FY 2025-26 and both LTM filings. In SBI's case, the match was only a sentence saying that assurance had been done.

**Result.** All 96 ranges were found, covering 719 pages (shared pages count once for each section), and none is flagged. 94 of them start at a heading; the other two are Infosys's Section A, which uses the fallback. A visual check of 12 unusual pages found no errors. That isn't an accuracy score: the rules were written while looking at these same 24 filings. Harsh then reviewed all 96 ranges and confirmed them without corrections. They're saved in `eval/gold_labels/section_pages.csv`, taken from the draft Harsh reviewed. `tests/test_section_labels.py` fails if the finder's output changes. CI doesn't have the parsed corpus, so there it only checks that the label file is complete; the comparison runs locally. Because the reviewer saw the finder's answers, and the rules were built on the same filings, these labels catch regressions but don't measure accuracy on new filings.
