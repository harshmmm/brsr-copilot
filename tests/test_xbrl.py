from datetime import date
from pathlib import Path

import pytest

from brsr.ingest.manifest import ManifestRow, sha256_file
from brsr.parse.xbrl import XbrlError, XbrlFact, check_fy, inline_value, load_xbrl, parse_xbrl
from brsr.storage.delta import query

NS = (
    'xmlns:xbrli="http://www.xbrl.org/2003/instance" '
    'xmlns:xbrldi="http://xbrl.org/2006/xbrldi" '
    'xmlns:ix="http://www.xbrl.org/2013/inlineXBRL" '
    'xmlns:c="https://www.sebi.gov.in/xbrl/2025-05-31/in-capmkt"'
)
DEFS = """
<xbrli:context id="Y"><xbrli:period><xbrli:startDate>2024-04-01</xbrli:startDate>
  <xbrli:endDate>2025-03-31</xbrli:endDate></xbrli:period></xbrli:context>
<xbrli:context id="I"><xbrli:period><xbrli:instant>2025-03-31</xbrli:instant></xbrli:period>
  <xbrli:scenario>
    <xbrldi:typedMember dimension="c:ExchangeAxis"><c:D>NSE</c:D></xbrldi:typedMember>
    <xbrldi:explicitMember dimension="c:GenderAxis">c:FemaleMember</xbrldi:explicitMember>
  </xbrli:scenario></xbrli:context>
<xbrli:unit id="GJ"><xbrli:measure>u:GJ</xbrli:measure></xbrli:unit>
<xbrli:unit id="Rate"><xbrli:divide>
  <xbrli:unitNumerator><xbrli:measure>u:GJ</xbrli:measure></xbrli:unitNumerator>
  <xbrli:unitDenominator><xbrli:measure>iso4217:INR</xbrli:measure></xbrli:unitDenominator>
</xbrli:divide></xbrli:unit>
"""
FY_END = '<c:DateOfEndOfFinancialYear contextRef="Y">2025-03-31</c:DateOfEndOfFinancialYear>'


def write_plain(path: Path, body: str) -> Path:
    path.write_text(f"<xbrli:xbrl {NS}>{DEFS}{FY_END}{body}</xbrli:xbrl>", encoding="utf-8")
    return path


def write_inline(path: Path, body: str) -> Path:
    html = f'<html xmlns="http://www.w3.org/1999/xhtml" {NS}><body>{DEFS}{body}</body></html>'
    path.write_text(html, encoding="utf-8")
    return path


def by_element(facts: list[XbrlFact]) -> dict[str, XbrlFact]:
    return {f.element: f for f in facts}


def test_plain_facts_periods_dimensions_and_units(tmp_path: Path) -> None:
    body = (
        '<c:Energy contextRef="Y" unitRef="GJ">20494.80</c:Energy>'
        '<c:Intensity contextRef="Y" unitRef="Rate">5E-7</c:Intensity>'
        '<c:Listed contextRef="I">Yes</c:Listed>'
    )
    facts = by_element(parse_xbrl(write_plain(tmp_path / "a.xml", body)))
    assert (facts["Energy"].value, facts["Energy"].unit) == ("20494.80", "GJ")
    assert facts["Energy"].context.period_start == date(2024, 4, 1)
    assert (facts["Intensity"].value, facts["Intensity"].unit) == ("0.0000005", "GJ/INR")
    listed = facts["Listed"]
    assert listed.unit is None
    assert listed.context.period_start is None
    assert listed.context.period_end == date(2025, 3, 31)
    assert listed.context.dims == (("ExchangeAxis", "NSE"), ("GenderAxis", "FemaleMember"))


@pytest.mark.parametrize(
    ("raw", "fmt", "scale", "sign", "numeric", "expected"),
    [
        ("14.06", None, "-2", None, True, "0.1406"),  # percentage stored as a fraction
        ("3,80,08,10,09,632", "ixt3:numdotdecimalin", "0", None, True, "3800810 09632"),
        ("5", None, "3", "-", True, "-5000"),
        ("0.000000052", None, None, None, True, "0.000000052"),
        ("01-04-2024", "ixt2:datedaymonthyear", None, None, False, "2024-04-01"),
        ("yes", "ixt2:booleantrue", None, None, False, "true"),
        ("All", None, None, None, False, "All"),
    ],
)
def test_inline_value(
    raw: str, fmt: str | None, scale: str | None, sign: str | None, numeric: bool, expected: str
) -> None:
    assert inline_value(raw, fmt, scale, sign, numeric) == expected.replace(" ", "")


@pytest.mark.parametrize(
    ("fmt", "sign", "numeric"),
    [("ixt:numcommadecimal", None, True), ("ixt:datelong", None, False), (None, "+", True)],
)
def test_unknown_inline_transforms_are_errors(fmt: str | None, sign: str, numeric: bool) -> None:
    with pytest.raises(XbrlError, match="unsupported"):
        inline_value("1", fmt, None, sign, numeric)


def test_inline_file_keeps_raw_and_collapses_identical_repeats(tmp_path: Path) -> None:
    rate = '<ix:nonFraction name="c:Rate" contextRef="Y" unitRef="GJ" scale="-2">14.06'
    name = '<ix:nonNumeric name="c:Name" contextRef="Y">A <b>Ltd</b></ix:nonNumeric>'
    path = write_inline(tmp_path / "a.html", f"<p>{rate}</ix:nonFraction></p>{name}{name}")
    facts = parse_xbrl(path)
    assert len(facts) == 2
    assert (by_element(facts)["Rate"].value_raw, by_element(facts)["Rate"].value) == (
        "14.06",
        "0.1406",
    )
    assert by_element(facts)["Name"].value == "A Ltd"


def test_conflicting_repeats_are_an_error(tmp_path: Path) -> None:
    body = '<c:Name contextRef="Y">A</c:Name><c:Name contextRef="Y">B</c:Name>'
    with pytest.raises(XbrlError, match="'A' and 'B'"):
        parse_xbrl(write_plain(tmp_path / "a.xml", body))


def test_inline_continuation_is_an_error(tmp_path: Path) -> None:
    body = '<ix:nonNumeric name="c:N" contextRef="Y" continuedAt="x">A</ix:nonNumeric>'
    with pytest.raises(XbrlError, match="unsupported Inline XBRL feature"):
        parse_xbrl(write_inline(tmp_path / "a.html", body))


def test_check_fy_rejects_another_years_filing(tmp_path: Path) -> None:
    facts = parse_xbrl(write_plain(tmp_path / "a.xml", ""))
    check_fy(facts, "2024-25")
    with pytest.raises(XbrlError, match="2026-03-31"):
        check_fy(facts, "2025-26")


def test_load_is_idempotent_and_lists_missing_and_changed(tmp_path: Path) -> None:
    path = write_plain(tmp_path / "a.xml", '<c:E contextRef="Y" unitRef="GJ">1.5</c:E>')
    ok = ManifestRow(
        company_id="TCS",
        company_name="TCS",
        sector="IT",
        fy="2024-25",
        doc_type="xbrl",
        file_path="a.xml",
        source_url="https://example.com/a.xml",
        sha256=sha256_file(path),
        downloaded_on=date(2026, 11, 14),
    )
    missing = ok.model_copy(update={"file_path": "absent.xml"})
    changed = ok.model_copy(update={"sha256": "0" * 64, "fy": "2025-26"})
    silver, seen = tmp_path / "silver", []
    for _ in range(2):
        report = load_xbrl(
            [ok, missing, changed],
            tmp_path,
            silver,
            log=lambda _: None,
            done=lambda r: seen.append(r.file_path),
        )
    assert report.parsed == ["TCS 2024-25"]
    assert report.missing == ["TCS 2024-25: absent.xml"]
    assert report.changed == ["TCS 2025-26: a.xml"]
    assert seen == ["a.xml", "absent.xml", "a.xml"] * 2
    rows = query("SELECT element, value, value_num FROM f ORDER BY 1", f=silver / "xbrl_facts")
    assert rows.to_pylist() == [
        {"element": "DateOfEndOfFinancialYear", "value": "2025-03-31", "value_num": None},
        {"element": "E", "value": "1.5", "value_num": 1.5},
    ]
