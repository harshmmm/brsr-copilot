from pathlib import Path

import pytest

from brsr.parse.sections import (
    Page,
    build_sections,
    find_headings,
    find_sections,
    heading_marker,
)
from brsr.storage.delta import query


@pytest.mark.parametrize(
    ("line", "marker"),
    [
        ("## SECTION A: GENERAL DISCLOSURES", "A"),
        ("Section C", "C"),
        ("PRINCIPLE 6: Businesses should respect the environment", "P6"),
        ("**Principle 3 :** Businesses should", "P3"),
        ("## P4: Businesses should respect the interests of", "P4"),  # IndusInd
        ("## खंड ए: सामान्य SECTION A: GENERAL DISCLOSURES", "A"),  # Bank of Baroda FY26
        ("| Principle 6: Businesses should | 31 |", None),  # contents or assurance table
        ("Policies under Principle 6 are listed below", None),
        ("Principle 10 of the UN Global Compact", None),
        ("PPE is provided to all staff", None),
        ("Principle 1 " + "long text " * 40, None),
    ],
)
def test_heading_marker(line: str, marker: str | None) -> None:
    assert heading_marker(line) == marker


def filing(**changes: str) -> list[Page]:
    """A small filing with a contents page, a policy list and an assurance report."""
    texts = {
        "p1": "Section A\nSection B\nSection C\nPrinciple 6",  # contents page, not in a table
        "p2": "SECTION A: GENERAL\nCIN: L1. Turnover rate. Differently-abled employees",
        "p3": "SECTION B: MANAGEMENT\nPrinciple 3\nPrinciple 6\nPrinciple 9",  # policy list
        "p4": "SECTION C: PERFORMANCE\nPRINCIPLE 1: Ethics\nPRINCIPLE 2: Products",
        "p5": "PRINCIPLE 3: Employees\nLTIFR, fatalities",
        "p6": "PRINCIPLE 4: Stakeholders\nPRINCIPLE 5: Human rights",
        "p7": "PRINCIPLE 6: Environment\nTotal energy consumed, Scope 1, Scope 2",
        "p8": "Water withdrawal and waste generated",
        "p9": "PRINCIPLE 7: Advocacy\nPRINCIPLE 8: Growth",
        "p10": "PRINCIPLE 9: Consumers\nNumber of consumer complaints",
        "p11": "Leadership indicators",
        "p12": "Independent Reasonable Assurance Report\nPRINCIPLE 6: energy",
        "p13": "Annexure",
    }
    texts.update(changes)
    return [Page(int(k[1:]), text) for k, text in texts.items()]


def spans(pages: list[Page]) -> dict[str, tuple[int, int]]:
    return {s: (r.start_page, r.end_page) for s, r in find_sections(pages).items()}


def test_ranges_ignore_contents_page_policy_list_and_assurance_report() -> None:
    assert spans(filing()) == {"A": (2, 3), "P3": (5, 6), "P6": (7, 9), "P9": (10, 12)}
    assert all(not r.missing for r in find_sections(filing()).values())


def test_hindi_text_does_not_exclude_a_page() -> None:
    pages = filing(p7="सिद्धांत 6: पर्यावरण\nPRINCIPLE 6: Env\n" + "ऊर्जा खपत " * 50)
    assert spans(pages)["P6"] == (7, 9)


def test_missing_principle_heading_does_not_break_the_others() -> None:
    pages = filing(p6="PRINCIPLE 4: Stakeholders")  # no P5 heading, as in Bank of Baroda FY26
    assert "P5" not in find_headings(pages)
    assert spans(pages) == spans(filing())


def test_first_question_is_the_fallback_for_a_missing_heading() -> None:
    pages = filing(p2="1. Corporate Identity\nNumber (CIN). Turnover rate. Differently abled")
    found = find_sections([p for p in pages if p.page_no != 1])["A"]
    assert (found.start_page, found.end_page, found.method) == (2, 3, "question/heading")


def test_missing_content_is_flagged_not_dropped() -> None:
    found = find_sections(filing(p8="Nothing here"))["P6"]
    assert (found.start_page, found.missing) == (7, ("water withdrawal", "waste generated"))


def test_p9_keeps_a_page_shared_with_assurance_and_runs_to_the_end_without_one() -> None:
    shared = filing(p11="4. Product information\nIndependent Assurance Statement")
    assert spans(shared)["P9"] == (10, 11)
    assert spans(filing(p12="Contact details"))["P9"] == (10, 13)


def test_no_headings_or_questions_gives_no_sections() -> None:
    assert find_sections([Page(1, "An unrelated document")]) == {}


def test_build_is_idempotent_and_reports_problems(tmp_path: Path) -> None:
    logs, seen = [], []
    filings = {("TCS", "2024-25"): filing(p8="x"), ("INFY", "2024-25"): [Page(1, "unrelated")]}
    for _ in range(2):
        build_sections(filings, tmp_path, logs.append, seen.append)
    assert seen == [13, 1] * 2
    assert "CHECK: P6" in logs[0]
    assert "NOT FOUND: A, P3, P6, P9" in logs[1]
    rows = query("SELECT section, start_page FROM s ORDER BY 1", s=tmp_path / "sections")
    assert rows["section"].to_pylist() == ["A", "P3", "P6", "P9"]
