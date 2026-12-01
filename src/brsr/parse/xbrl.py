"""Read BRSR XBRL (plain instances and Inline XBRL) into one fact model, and load silver."""

import json
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pyarrow as pa

from brsr.ingest.manifest import ManifestRow, sha256_file
from brsr.parse.silver import ParseReport
from brsr.storage.delta import replace_partition

PARSER_VERSION = "xbrl-1"

_XBRLI = "{http://www.xbrl.org/2003/instance}"
_XBRLDI = "{http://xbrl.org/2006/xbrldi}"
_IX = "{http://www.xbrl.org/2013/inlineXBRL}"

FACTS_SCHEMA = pa.schema(
    [
        ("company_id", pa.string()),
        ("fy", pa.string()),
        ("parser_version", pa.string()),
        ("file_sha256", pa.string()),
        ("element", pa.string()),
        ("context_id", pa.string()),
        ("period_start", pa.date32()),  # null for instant (point-in-time) facts
        ("period_end", pa.date32()),
        ("dims_json", pa.string()),
        ("unit", pa.string()),  # null for non-numeric facts
        ("value_raw", pa.string()),
        ("value", pa.string()),  # exact value after transforms and scale
        ("value_num", pa.float64()),
    ]
)


class XbrlError(ValueError):
    """The file uses something this parser doesn't handle, or isn't the expected filing."""


@dataclass(frozen=True)
class Context:
    period_start: date | None
    period_end: date
    dims: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class XbrlFact:
    element: str
    context_id: str
    context: Context
    unit: str | None
    value_raw: str
    value: str


def _local(name: str) -> str:
    """Drop a namespace: '{uri}Name' or 'prefix:Name' -> 'Name'."""
    return name.rsplit("}", 1)[-1].rsplit(":", 1)[-1]


def _text(element: ET.Element) -> str:
    return "".join(element.itertext()).strip()


def _context(element: ET.Element) -> Context:
    def day(tag: str) -> date | None:
        found = element.find(f"{_XBRLI}period/{_XBRLI}{tag}")
        return None if found is None else date.fromisoformat(_text(found))

    end = day("instant") or day("endDate")
    if end is None:
        raise XbrlError(f"context {element.get('id')} has no end date or instant")
    members = [e for e in element.iter() if e.tag.startswith(_XBRLDI)]
    dims = sorted((_local(m.attrib["dimension"]), _local(_text(m))) for m in members)
    return Context(day("startDate"), end, tuple(dims))


def _unit(element: ET.Element) -> str:
    def measures(parent: ET.Element) -> str:
        return "*".join(_local(_text(m)) for m in parent.iter(f"{_XBRLI}measure"))

    divide = element.find(f"{_XBRLI}divide")
    if divide is None:
        return measures(element)
    top, bottom = (divide.find(f"{_XBRLI}unit{p}") for p in ("Numerator", "Denominator"))
    if top is None or bottom is None:
        raise XbrlError(f"unit {element.get('id')} has an incomplete divide")
    return f"{measures(top)}/{measures(bottom)}"


def inline_value(
    raw: str, fmt: str | None, scale: str | None, sign: str | None, numeric: bool
) -> str:
    """Apply an Inline XBRL transform, then scale and sign. Unknown formats are errors."""
    name = _local(fmt) if fmt else None
    if not numeric:
        if name is None:
            return raw
        if name == "booleantrue":
            return "true"
        if name == "datedaymonthyear":
            return datetime.strptime(raw, "%d-%m-%Y").date().isoformat()
        raise XbrlError(f"unsupported inline text format: {fmt}")
    if name not in (None, "numdotdecimalin"):
        raise XbrlError(f"unsupported inline number format: {fmt}")
    if sign not in (None, "-"):
        raise XbrlError(f"unsupported inline sign: {sign}")
    digits = raw.replace(",", "") if name else raw
    number = Decimal(digits).scaleb(int(scale or 0))
    return format(-number if sign else number, "f")


def _plain_facts(root: ET.Element) -> Iterator[tuple[str, ET.Element, str]]:
    for e in root:
        if "contextRef" in e.attrib:
            value = _text(e)
            yield _local(e.tag), e, format(Decimal(value), "f") if "unitRef" in e.attrib else value


def _inline_facts(root: ET.Element) -> Iterator[tuple[str, ET.Element, str]]:
    for e in root.iter():
        if e.tag in (f"{_IX}fraction", f"{_IX}tuple") or "continuedAt" in e.attrib:
            raise XbrlError(f"unsupported Inline XBRL feature: {_local(e.tag)}")
        if e.tag in (f"{_IX}nonFraction", f"{_IX}nonNumeric"):
            numeric = e.tag == f"{_IX}nonFraction"
            args = (e.get("format"), e.get("scale"), e.get("sign"), numeric)
            yield _local(e.attrib["name"]), e, inline_value(_text(e), *args)


def parse_xbrl(path: Path) -> list[XbrlFact]:
    """Every fact in the file. Exact repeats collapse to one; conflicting repeats are errors."""
    root = ET.parse(path).getroot()
    if root.tag == f"{_XBRLI}xbrl":
        found = _plain_facts(root)
    elif _local(root.tag) == "html":
        found = _inline_facts(root)
    else:
        raise XbrlError(f"{path.name}: not an XBRL instance or Inline XBRL ({root.tag})")

    contexts = {e.attrib["id"]: _context(e) for e in root.iter(f"{_XBRLI}context")}
    units = {e.attrib["id"]: _unit(e) for e in root.iter(f"{_XBRLI}unit")}
    facts: dict[tuple[str, str, str | None], XbrlFact] = {}
    for element, e, value in found:
        ctx, unit_ref = e.attrib["contextRef"], e.get("unitRef")
        unit = units[unit_ref] if unit_ref else None
        fact = XbrlFact(element, ctx, contexts[ctx], unit, _text(e), value)
        first = facts.setdefault((element, ctx, unit_ref), fact)
        if first.value != fact.value:
            raise XbrlError(f"{path.name}: {element} in {ctx} is {first.value!r} and {value!r}")
    if not facts:
        raise XbrlError(f"{path.name}: no facts found")
    return list(facts.values())


def check_fy(facts: Iterable[XbrlFact], fy: str) -> None:
    """Guard against a filing saved under the wrong year."""
    expected = f"{int(fy[:4]) + 1}-03-31"
    ends = {f.value for f in facts if f.element == "DateOfEndOfFinancialYear"}
    if ends != {expected}:
        raise XbrlError(f"financial year ends {sorted(ends)}, but the manifest says {expected}")


def facts_table(row: ManifestRow, facts: list[XbrlFact]) -> pa.Table:
    records = [
        {
            "company_id": row.company_id,
            "fy": row.fy,
            "parser_version": PARSER_VERSION,
            "file_sha256": row.sha256,
            "element": f.element,
            "context_id": f.context_id,
            "period_start": f.context.period_start,
            "period_end": f.context.period_end,
            "dims_json": json.dumps(dict(f.context.dims)),
            "unit": f.unit,
            "value_raw": f.value_raw,
            "value": f.value,
            "value_num": float(f.value) if f.unit else None,
        }
        for f in facts
    ]
    return pa.Table.from_pylist(records, schema=FACTS_SCHEMA)


def load_xbrl(
    rows: list[ManifestRow],
    bronze: Path,
    silver: Path,
    log: Callable[[str], None] = print,
    done: Callable[[ManifestRow], None] = lambda row: None,
) -> ParseReport:
    """Load each XBRL file into `xbrl_facts`, replacing its partition. It's fast, so no skipping."""
    report = ParseReport([], [], [], [])
    for row in rows:
        label = f"{row.company_id} {row.fy}"
        path = bronze / row.file_path
        if not path.is_file():
            report.missing.append(f"{label}: {row.file_path}")
        elif sha256_file(path) != row.sha256:
            report.changed.append(f"{label}: {row.file_path}")
        else:
            facts = parse_xbrl(path)
            check_fy(facts, row.fy)
            partition = {"company_id": row.company_id, "fy": row.fy}
            replace_partition(silver / "xbrl_facts", facts_table(row, facts), partition)
            log(f"  {label}: {len(facts)} facts")
            report.parsed.append(label)
        done(row)
    return report
