"""`brsr` command-line entry point. One command per pipeline stage."""

from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

import typer

from brsr.ingest.manifest import ManifestRow, check_manifest, fill_hashes, read_manifest

if TYPE_CHECKING:
    from brsr.parse.silver import ParseReport

app = typer.Typer(no_args_is_help=True, add_completion=False)

DEFAULT_MANIFEST = Path("data/bronze/manifest.csv")
DEFAULT_SILVER = Path("data/silver")


class Parser(StrEnum):
    pymupdf = "pymupdf"
    docling = "docling"


def _page_count(path: Path) -> int:
    """Pages in a PDF, or 0 if it's missing (missing files are reported, not parsed)."""
    import pymupdf

    if not path.is_file():
        return 0
    with pymupdf.open(path) as doc:
        return doc.page_count


def _manifest_rows(
    manifest: Path, doc_type: str, company: str | None, fy: str | None
) -> list[ManifestRow]:
    """Manifest rows of one type that match the filters; exits if invalid or none match."""
    rows, problems = read_manifest(manifest)
    if problems:
        for p in problems:
            typer.echo(f"  - {p}", err=True)
        raise typer.Exit(1)
    rows = [
        r
        for r in rows
        if r.doc_type == doc_type and company in (None, r.company_id) and fy in (None, r.fy)
    ]
    if not rows:
        typer.echo(f"No {doc_type} rows match the filters.", err=True)
        raise typer.Exit(2)
    return rows


def _echo_above(bar: Any, line: str) -> None:
    """Clear the progress bar's line, print `line`, then redraw the bar."""
    typer.echo("\r\x1b[2K" + line)
    bar.render_progress()


def _print_report(report: "ParseReport") -> None:
    typer.echo(f"Parsed {len(report.parsed)}, already up to date {len(report.skipped)}.")
    for title, items in (("Missing", report.missing), ("Changed since hashed", report.changed)):
        if items:
            typer.echo(f"{title} ({len(items)}), not parsed:")
            for item in items:
                typer.echo(f"  - {item}")


@app.callback()
def main() -> None:
    """BRSR copilot pipeline."""


@app.command()
def ingest(
    manifest: Annotated[Path, typer.Option(help="Path to manifest.csv.")] = DEFAULT_MANIFEST,
    check: Annotated[bool, typer.Option("--check", help="Validate against files.")] = False,
    hashes: Annotated[bool, typer.Option("--fill-hashes", help="Fill missing sha256.")] = False,
) -> None:
    """Validate the filing manifest (bronze loading arrives in a later milestone)."""
    if not (check or hashes):
        typer.echo("Nothing to do: pass --check and/or --fill-hashes.")
        raise typer.Exit(2)

    bronze_dir = manifest.parent
    if hashes:
        n = fill_hashes(manifest, bronze_dir)
        typer.echo(f"Filled sha256 for {n} row(s).")

    if check:
        rows, problems = read_manifest(manifest)
        if not problems:
            problems = check_manifest(rows, bronze_dir)
        for p in problems:
            typer.echo(f"  - {p}", err=True)
        if problems:
            typer.echo(f"Manifest check FAILED: {len(problems)} problem(s).", err=True)
            raise typer.Exit(1)
        typer.echo(f"Manifest OK: {len(rows)} file(s).")


@app.command()
def parse(
    parser: Annotated[Parser, typer.Option(help="PDF parser.")] = Parser.pymupdf,
    company: Annotated[str | None, typer.Option(help="Only this NSE symbol.")] = None,
    fy: Annotated[str | None, typer.Option(help="Only this financial year, e.g. 2024-25.")] = None,
    force: Annotated[bool, typer.Option("--force", help="Reparse even if unchanged.")] = False,
    manifest: Annotated[Path, typer.Option(help="Path to manifest.csv.")] = DEFAULT_MANIFEST,
    silver: Annotated[Path, typer.Option(help="Silver directory.")] = DEFAULT_SILVER,
) -> None:
    """Parse manifest PDFs into silver pages/tables. Missing files are listed, not fatal."""
    from brsr.parse.silver import parse_filings

    if parser is Parser.docling:
        from brsr.parse import pdf_docling as mod
    else:
        from brsr.parse import pdf_pymupdf as mod

    rows = _manifest_rows(manifest, "pdf", company, fy)

    pages = {r.file_path: _page_count(manifest.parent / r.file_path) for r in rows}
    typer.echo(f"Parsing {len(rows)} PDF(s), {sum(pages.values())} pages, with {mod.version()}")
    if hasattr(mod, "warmup"):
        mod.warmup()  # keep one-off model loading out of the per-filing timings

    # Page-weighted, so the ETA reflects that a 168-page filing takes longer than a 31-page one.
    with typer.progressbar(
        length=max(1, sum(pages.values())), label="Pages", show_pos=True, show_eta=True
    ) as bar:

        def log(line: str) -> None:
            _echo_above(bar, line)

        report = parse_filings(
            rows,
            manifest.parent,
            silver,
            mod.parse,
            mod.NAME,
            mod.version(),
            force,
            log,
            done=lambda r: bar.update(pages[r.file_path]),
        )
    _print_report(report)


@app.command("parse-xbrl")
def parse_xbrl_files(
    company: Annotated[str | None, typer.Option(help="Only this NSE symbol.")] = None,
    fy: Annotated[str | None, typer.Option(help="Only this financial year, e.g. 2024-25.")] = None,
    manifest: Annotated[Path, typer.Option(help="Path to manifest.csv.")] = DEFAULT_MANIFEST,
    silver: Annotated[Path, typer.Option(help="Silver directory.")] = DEFAULT_SILVER,
) -> None:
    """Load manifest XBRL files (plain and Inline) into silver xbrl_facts."""
    from brsr.parse.xbrl import load_xbrl

    rows = _manifest_rows(manifest, "xbrl", company, fy)
    with typer.progressbar(length=len(rows), label="Files", show_pos=True, show_eta=True) as bar:

        def log(line: str) -> None:
            _echo_above(bar, line)

        report = load_xbrl(rows, manifest.parent, silver, log, done=lambda _: bar.update(1))
    _print_report(report)


@app.command()
def sections(
    silver: Annotated[Path, typer.Option(help="Silver directory.")] = DEFAULT_SILVER,
) -> None:
    """Find the pages of Section A and Principles 3, 6 and 9 in each parsed filing."""
    from brsr.parse.sections import build_sections, load_pages

    filings = load_pages(silver)
    total = sum(len(pages) for pages in filings.values())
    with typer.progressbar(length=total, label="Pages", show_pos=True, show_eta=True) as bar:

        def log(line: str) -> None:
            _echo_above(bar, line)

        build_sections(filings, silver, log, done=bar.update)
    typer.echo(f"Sections stored for {len(filings)} filing(s).")
