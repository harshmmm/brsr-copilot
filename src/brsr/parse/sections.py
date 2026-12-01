"""Find the page ranges of the BRSR sections we extract from. Rules only: no LLM, no XBRL."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pyarrow as pa

from brsr.storage.delta import query, replace_partition

FINDER_VERSION = "sections-1"
SECTIONS = ("A", "P3", "P6", "P9")

# Ranges are whole pages, and include the page where the next section starts. P9 is last, so it
# runs to the first page that mentions the assurance report, or to the end of the file.
_NEXT = {"A": "B", "P3": "P4", "P6": "P7"}

_MARKER = re.compile(r"^(?:section\s*[-–:]?\s*([abc])|(?:principle\s*[-–:]?\s*|p)([1-9]))\b", re.I)
_DEVANAGARI = re.compile(r"[ऀ-ॿ]+")
_MAX_HEADING = 260

# The first question of each section in SEBI's format: the fallback when a heading is missing.
_FIRST_QUESTION = {
    "A": r"corporate identity (?:number|no)",
    "B": r"policy and management processes",
    "P3": r"measures for the well-?\s?being of employees",
    "P4": r"processes for identifying key stakeholder",
    "P6": r"details of total energy consumption",
    "P7": r"number of affiliations with trade",
    "P9": r"mechanisms in place to receive and respond to consumer",
}
# Content we need from each section. A range without it is flagged for review.
_MUST_CONTAIN = {
    "A": (r"corporate identity|\bCIN\b", r"turnover rate", r"differently[- ]abled"),
    "P3": (r"lost time injury|LTIFR", r"fatalit"),
    "P6": (r"total energy consum", r"scope 1", r"scope 2", r"water withdrawal", r"waste generated"),
    "P9": (r"consumer complaints",),
}
_ASSURANCE = re.compile(
    r"independent (?:\w+['’]?s? ){0,3}(?:reasonable |limited )?assurance"
    r"|(?:reasonable|limited) assurance (?:report|statement|conclusion)"
    r"|assurance statement",
    re.I,
)


@dataclass(frozen=True)
class Page:
    page_no: int
    text: str


@dataclass(frozen=True)
class SectionRange:
    section: str
    start_page: int
    end_page: int
    method: str  # how the start and end were found, e.g. "heading/heading"
    missing: tuple[str, ...]  # required content not found in the range


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def heading_marker(line: str) -> str | None:
    """'## SECTION A: ...' -> 'A', 'PRINCIPLE 6: ...' or 'P6: ...' -> 'P6'. Table rows -> None.

    Bilingual filings print the Hindi heading first on the same line, so Hindi is removed.
    """
    if line.lstrip().startswith("|"):
        return None
    text = re.sub(r"^[\W_]+", "", _DEVANAGARI.sub(" ", line))
    match = _MARKER.match(text)
    if not match or len(text) > _MAX_HEADING:
        return None
    return match[1].upper() if match[1] else f"P{match[2]}"


def find_headings(pages: list[Page]) -> dict[str, int]:
    """Page of each section and principle heading, in document order around Section C."""
    found = [
        (marker, page.page_no)
        for page in pages
        for line in page.text.splitlines()
        if (marker := heading_marker(line))
    ]

    def last_before(marker: str, limit: int) -> int | None:
        return next((i for i in range(limit - 1, -1, -1) if found[i][0] == marker), None)

    c = last_before("C", len(found))
    if c is None:
        return {}
    starts = {"C": found[c][1]}
    limit = c
    for marker in ("B", "A"):  # last one before the next section, so contents pages don't win
        i = last_before(marker, limit)
        if i is not None:
            starts[marker] = found[i][1]
            limit = i
    position = c
    for marker in (f"P{n}" for n in range(1, 10)):
        i = next((i for i in range(position + 1, len(found)) if found[i][0] == marker), None)
        if i is not None:
            starts[marker] = found[i][1]
            position = i
    return starts


def _question_page(pages: list[Page], marker: str) -> int | None:
    rx = re.compile(_FIRST_QUESTION[marker], re.I)
    return next((p.page_no for p in pages if rx.search(flat(p.text))), None)


def _p9_end(pages: list[Page], start: int) -> tuple[int, str]:
    for page in pages:
        if page.page_no > start and _ASSURANCE.search(flat(page.text)):
            return page.page_no, "assurance"
    return pages[-1].page_no, "last page"


def find_sections(pages: list[Page]) -> dict[str, SectionRange]:
    """Inclusive page range per section. A section whose start or end isn't found is left out."""
    headings = find_headings(pages)

    def locate(marker: str) -> tuple[int | None, str]:
        if marker in headings:
            return headings[marker], "heading"
        return _question_page(pages, marker), "question"

    out = {}
    for section in SECTIONS:
        start, start_method = locate(section)
        if start is None:
            continue
        if section in _NEXT:
            end, end_method = locate(_NEXT[section])
        else:
            end, end_method = _p9_end(pages, start)
        if end is None or end < start:
            continue
        text = flat(" ".join(p.text for p in pages if start <= p.page_no <= end))
        missing = tuple(rx for rx in _MUST_CONTAIN[section] if not re.search(rx, text, re.I))
        method = f"{start_method}/{end_method}"
        out[section] = SectionRange(section, start, end, method, missing)
    return out


SECTIONS_SCHEMA = pa.schema(
    [
        ("company_id", pa.string()),
        ("fy", pa.string()),
        ("finder_version", pa.string()),
        ("section", pa.string()),
        ("start_page", pa.int32()),
        ("end_page", pa.int32()),
        ("method", pa.string()),
        ("missing", pa.string()),
    ]
)


def sections_table(company_id: str, fy: str, ranges: dict[str, SectionRange]) -> pa.Table:
    records = [
        {
            "company_id": company_id,
            "fy": fy,
            "finder_version": FINDER_VERSION,
            "section": r.section,
            "start_page": r.start_page,
            "end_page": r.end_page,
            "method": r.method,
            "missing": "; ".join(r.missing),
        }
        for r in ranges.values()
    ]
    return pa.Table.from_pylist(records, schema=SECTIONS_SCHEMA)


def load_pages(silver: Path, parser: str = "docling") -> dict[tuple[str, str], list[Page]]:
    rows = query(
        f"SELECT company_id, fy, page_no, text FROM p WHERE parser = '{parser}' "
        "ORDER BY company_id, fy, page_no",
        p=silver / "pages",
    ).to_pylist()
    filings: dict[tuple[str, str], list[Page]] = {}
    for r in rows:
        filings.setdefault((r["company_id"], r["fy"]), []).append(Page(r["page_no"], r["text"]))
    return filings


def build_sections(
    filings: dict[tuple[str, str], list[Page]],
    silver: Path,
    log: Callable[[str], None] = print,
    done: Callable[[int], None] = lambda n_pages: None,
) -> None:
    """Find and store the section ranges of each filing, replacing its partition."""
    for (company_id, fy), pages in filings.items():
        ranges = find_sections(pages)
        partition = {"company_id": company_id, "fy": fy}
        table = sections_table(company_id, fy, ranges)
        replace_partition(silver / "sections", table, partition)
        not_found = [s for s in SECTIONS if s not in ranges]
        flagged = [r.section for r in ranges.values() if r.missing]
        log(f"  {company_id} {fy}: {_summary(ranges)}{_notes(not_found, flagged)}")
        done(len(pages))


def _summary(ranges: dict[str, SectionRange]) -> str:
    return ", ".join(f"{r.section} {r.start_page}-{r.end_page}" for r in ranges.values())


def _notes(not_found: list[str], flagged: list[str]) -> str:
    notes = [("NOT FOUND", not_found), ("CHECK", flagged)]
    return "".join(f" | {title}: {', '.join(items)}" for title, items in notes if items)
