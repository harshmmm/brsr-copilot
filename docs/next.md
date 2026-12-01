# Ideas parked for later

Things that are out of scope for the current milestone. Not commitments.

## Open questions for later milestones
- **Where the BRSR starts (M2).** Some PDFs carry other content first: Bank of Baroda FY 2024-25 Section A starts on page 106 of 187; Indian Bank puts a Hindi version before the English one; several NSE copies have a cover letter on page 1. The full Docling parse found 332 mostly-Hindi pages (devanagari_ratio > 0.3) and 29 near-empty pages (< 50 characters) that section detection should skip.
- **Source URLs to replace with NSE originals:** Federal Bank FY 2024-25 (Business Standard copy). Infosys FY 2024-25 URL could not be verified (site returns 403 to scripts).
- **XBRL element names across taxonomy versions (M3).** `xbrl_facts` stores element names as filed, from three versions: 2024-04-30 (Indian Bank, Bank of Baroda and LTM FY 2024-25), 2025-05-31 (the other FY 2024-25 filings) and 2026-02-28 (all FY 2025-26). Before scoring, check that each metric maps to the right element in every version.
- **XBRL source URLs are the NSE listing page**, not per-file links, because NSE's archive path for XBRL files wasn't confirmed. Replace them if direct links turn up.
- **PDF vs XBRL disagreements found during M1 (M3).** Hand-checked, not parser errors:
  TCS FY 2023-24 total energy prints 1,70,91,82,976 MJ vs XBRL 1709182975 (off by 1);
  Bank of Baroda FY 2023-24 non-renewable and total energy print …922.96 / …233.46 vs XBRL …922.95 / …233.45;
  Axis FY 2025-26 never prints the Scope 1 total (only CO2/CH4/N2O, which sum to the XBRL's 11,644.43).
  The ±2% extraction tolerance absorbs the first two; the Axis case means some XBRL totals must be derived, not found.
- **BRSR section detection (M2).** Tag each silver page with its BRSR section/principle so extraction can run per section (brief decision 2). Deferred from M1.
- **Docling table warnings (M2/M3).** The full parse logged 4 tables whose structure was discarded at the decode limit (text kept as one cell; the log does not name the filing, so find them by tables with a single cell) and 84 warnings about cells dropped because they fit no row or column. Check whether any Principle 6 metric sits in one of these tables when extraction accuracy comes in.
- **Progress within a filing.** `brsr parse`'s bar moves once per filing, so a 10-minute filing shows no movement. Docling doesn't expose per-page progress; revisit only if it becomes annoying.
- **Hybrid parsing (D006 option 3). Parse with PyMuPDF (~9× faster) and fall back to Docling only for pages whose tables lack ruling lines. Needs a measured test for "no grid lines" first; only worth it if the corpus grows a lot.
- **Gemini provider.** Dropped from M2 (D007). The client interface leaves room for it. The only usable text-model row in the AI Studio screenshot on 2026-12-01 was Gemini 4 Hydrogen: 5 requests/min, 250K tokens/min, 20 requests/day. Flash and Flash-Lite text models weren't in view.
- **Batch API.** Half price, but asynchronous. Not worth the extra code at Haiku prices; reconsider if extraction moves to Sonnet.
- **Scoring against imperfect XBRL (M3).** D012 found prior-year intensities that disagree with the filing's own PDFs, and intensity units that are wrong (9.52 kL per crore tagged as kL per INR; PPP intensity tagged as GJ/INR but printed per million USD). Score each filing on its current-year values only. For intensities, calculate the expected value from XBRL inputs (e.g. energy ÷ turnover) instead of using the tagged intensity. Log disagreements; don't edit the answer key.
- **Wrong-company check for XBRL.** The loader checks the financial year but not the company. Placeholder CINs (D002) and a symbol that exists only in the newest taxonomy mean there's no single ID to check across all files.
