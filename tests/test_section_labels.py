"""The section finder must keep matching the page ranges Harsh confirmed (D013)."""

import csv
from pathlib import Path

import pytest

from brsr.parse.sections import SECTIONS, find_sections, load_pages

ROOT = Path(__file__).parents[1]
LABELS = ROOT / "eval" / "gold_labels" / "section_pages.csv"
SILVER = ROOT / "data" / "silver"

Key = tuple[str, str, str]


def read_labels() -> dict[Key, tuple[int, int]]:
    with LABELS.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    labels = {
        (r["company_id"], r["fy"], r["section"]): (int(r["start_page"]), int(r["end_page"]))
        for r in rows
    }
    assert len(labels) == len(rows), "duplicate label"
    return labels


def test_labels_cover_every_section_of_every_filing() -> None:
    labels = read_labels()
    filings = {(company, fy) for company, fy, _ in labels}
    assert len(filings) == 24
    assert set(labels) == {(company, fy, s) for company, fy in filings for s in SECTIONS}
    assert all(1 <= start <= end for start, end in labels.values())


@pytest.mark.skipif(not (SILVER / "pages").exists(), reason="needs the parsed corpus (not in git)")
def test_finder_matches_confirmed_ranges() -> None:
    found = {
        (company, fy, r.section): (r.start_page, r.end_page)
        for (company, fy), pages in load_pages(SILVER).items()
        for r in find_sections(pages).values()
    }
    assert found == read_labels()
