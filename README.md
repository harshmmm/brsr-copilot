# brsr-copilot

A local copilot over SEBI BRSR sustainability filings: PDF and XBRL → bronze/silver/gold Delta tables → LLM extraction with source pages → cited Q&A. See [docs/brief.md](docs/brief.md).

## Setup

```sh
uv sync
cp .env.example .env   # add your ANTHROPIC_API_KEY (only needed for LLM steps)
```

## Adding filings

1. Save PDFs to `data/bronze/filings/` and XBRL files to `data/bronze/xbrl/`.
2. Add one row per file to `data/bronze/manifest.csv` (leave `sha256` empty).
3. `uv run brsr ingest --fill-hashes --check`

## Pipeline

```sh
uv run brsr parse --parser docling   # PDFs -> data/silver/{pages,tables,parse_runs}
uv run brsr parse-xbrl               # XBRL + Inline XBRL -> data/silver/xbrl_facts
uv run brsr sections                 # page ranges of Section A, P3, P6, P9 -> data/silver/sections
```

`parse` skips unchanged filings (keyed by file sha256 + parser version); `--force` reparses. `parse-xbrl` takes seconds, so it reloads every time. Long runs show a page-weighted progress bar with ETA.

## Latest evaluation

**PDF parser comparison** (2026-11-16, [report](eval/reports/parser_compare_20261116-192521.md), decision [D006](docs/decisions.md)): scored against each filing's own XBRL.

| | XBRL values found | P6 table rows intact | s/filing |
|---|---|---|---|
| TCS + Axis, PyMuPDF | 75/78 (96%) | 10/19 (53%) | 32 |
| TCS + Axis, **Docling** | 75/78 (96%) | **17/19 (89%)** | 290 |
| Bank of Baroda, PyMuPDF | 27/29 (93%) | 6/8 (75%) | 87 |
| Bank of Baroda, Docling | 27/29 (93%) | 6/8 (75%) | 835 |

All misses shared by both parsers are PDF/XBRL disagreements, verified by hand. Full corpus parsed with Docling: 24 filings, 1,688 pages, 2,812 tables, 2.1 h on a laptop CPU.

## Docs

- [docs/brief.md](docs/brief.md) — problem, scope, metrics, milestones
- [docs/build_log.md](docs/build_log.md) — what has been built, step by step, with reasons
- [docs/decisions.md](docs/decisions.md) — design decisions D001–D013 with options and measurements
- [docs/next.md](docs/next.md) — open questions and parked ideas

## Development

```sh
uv run pytest
uv run ruff check . && uv run ruff format .
```
