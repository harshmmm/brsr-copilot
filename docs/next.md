# Ideas parked for later

Things that are out of scope for the current milestone. Not commitments.

## Open questions for later milestones
- **Source URLs to replace with NSE originals:** Federal Bank FY 2024-25 (Business Standard copy). Infosys FY 2024-25 URL could not be verified (site returns 403 to scripts).
- **XBRL element names across taxonomy versions (M3).** `xbrl_facts` stores element names as filed, from three versions: 2024-04-30 (Indian Bank, Bank of Baroda and LTM FY 2024-25), 2025-05-31 (the other FY 2024-25 filings) and 2026-02-28 (all FY 2025-26). Before scoring, check that each metric maps to the right element in every version.
- **XBRL source URLs are the NSE listing page**, not per-file links, because NSE's archive path for XBRL files wasn't confirmed. Replace them if direct links turn up.
- **PDF vs XBRL disagreements found during M1 (M3).** Hand-checked, not parser errors:
  TCS FY 2023-24 total energy prints 1,70,91,82,976 MJ vs XBRL 1709182975 (off by 1);
  Bank of Baroda FY 2023-24 non-renewable and total energy print …922.96 / …233.46 vs XBRL …922.95 / …233.45;
  Axis FY 2025-26 never prints the Scope 1 total (only CO2/CH4/N2O, which sum to the XBRL's 11,644.43).
  The ±2% extraction tolerance absorbs the first two; the Axis case means some XBRL totals must be derived, not found.
- **Docling table warnings (M2/M3).** The full parse logged 4 tables whose structure was discarded at the decode limit (text kept as one cell; the log does not name the filing, so find them by tables with a single cell) and 84 warnings about cells dropped because they fit no row or column. Check whether any Principle 6 metric sits in one of these tables when extraction accuracy comes in.
- **Progress within a filing.** `brsr parse`'s bar moves once per filing, so a 10-minute filing shows no movement. Docling doesn't expose per-page progress; revisit only if it becomes annoying.
- **Hybrid parsing (D006 option 3). Parse with PyMuPDF (~9× faster) and fall back to Docling only for pages whose tables lack ruling lines. Needs a measured test for "no grid lines" first; only worth it if the corpus grows a lot.
- **Gemini provider.** Dropped from M2 (D007). The client interface leaves room for it. The only usable text-model row in the AI Studio screenshot on 2026-12-01 was Gemini 4 Hydrogen: 5 requests/min, 250K tokens/min, 20 requests/day. Flash and Flash-Lite text models weren't in view.
- **Batch API.** Half price, but asynchronous. Not worth the extra code at Haiku prices; reconsider if extraction moves to Sonnet.
- **Scoring against imperfect XBRL (M3).** D012 found prior-year intensities that disagree with the filing's own PDFs, and intensity units that are wrong (9.52 kL per crore tagged as kL per INR; PPP intensity tagged as GJ/INR but printed per million USD). Score each filing on its current-year values only. For intensities, calculate the expected value from XBRL inputs (e.g. energy ÷ turnover) instead of using the tagged intensity. Log disagreements; don't edit the answer key.
- **Wrong-company check for XBRL.** The loader checks the financial year but not the company. Placeholder CINs (D002) and a symbol that exists only in the newest taxonomy mean there's no single ID to check across all files.
- **XBRL scale errors in turnover and revenue (M3).** Found in 5 filings; don't edit the answer key. Section A turnover has the wrong scale in XBRL for Infosys FY 2025-26 (136592) and Indian Bank FY 2025-26 (77441.29), both tagged in INR but actually in crore, and Persistent FY 2024-25 (117280.21), actually in millions. `RevenueFromOperations` is 10 times too small for Axis FY 2024-25, 10 times too large for Bank of Baroda FY 2024-25 and Indian Bank FY 2025-26, and in millions for Persistent FY 2024-25. The turnover errors were checked against the printed turnover, and the revenue errors against printed energy divided by printed intensity. Reported intensities in those filings' XBRL carry the same errors, so calculating expected intensities from XBRL inputs (above) isn't safe for them.
- **IndusInd FY 2024-25 energy unit (M2/M3).** The PDF and XBRL both say kJ (3,67,106 printed), but the FY 2025-26 PDF prints the same year as 3,67,105 in GJ. How to handle it is awaiting a decision.

## Decisions waiting for Harsh (M2 step 3, asked 2026-12-01)
No step 3 code is written until these are answered. The recommended answer is "A, A, drop".
Once decided, move each one to `decisions.md`.

1. **Intensities.** Filings divide by revenue from operations, not Section A turnover. Using turnover changes the result by more than 2% in 12 of 24 filings (Infosys +26% / +31%, Tech Mahindra +19% / +16%, Bank of Baroda -11% in both years, SBI -8% / -7%).
   - **A (recommended):** extract the printed intensity, and let code convert it to a per-crore unit. If the unit is unclear, code compares total ÷ intensity with turnover, and accepts a scale only if exactly one is plausible. Otherwise the row is logged and left out of gold. Downsides: rounding (Coforge FY 2025-26's energy intensity is about 12% off), and Persistent FY 2025-26's row looks blank in the parsed text. It's also an exception to the CLAUDE.md rule that code calculates intensities, so CLAUDE.md would need updating. Turnover stays as its own metric.
   - **B:** keep calculating from turnover. It won't match reported intensities, and it's a poor fit for Infosys and Tech Mahindra, which report on a consolidated basis.
2. **IndusInd FY 2024-25 "kJ".**
   - **A (recommended):** a correction for this filing only, in a small file listing the affected energy values, the unit to use and the FY 2025-26 PDF page that supports it (p. 24). Keep `unit_raw` as printed, flag the rows, and report them separately in M3, because the XBRL has the same error.
   - **B:** use kJ as printed, which is a million times too small.
   - **C:** leave those values out of gold.
3. **CSR spend.** Recommended: drop it, leaving 25 metrics. A line-based search found it in Section A only for LTM, and XBRL has no total to check against. The search could miss a figure that's split across lines.
