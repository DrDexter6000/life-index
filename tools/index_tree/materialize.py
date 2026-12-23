#!/usr/bin/env python3
"""Deterministic materialized Index B navigation documents."""

from __future__ import annotations

import contextlib
import os
import re
import hashlib
import json
import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .builder import safe_relative_path
from tools.digest.admission import AdmittedDigest, scan_digest_admission
from tools.lib.facet_canonicalization import FacetCanonicalizer, load_facet_canonicalizer
from tools.lib.fragment_notes import split_fragment_notes
from tools.lib.frontmatter import (
    empty_indexable_metadata,
    indexable_date,
    normalize_indexable_metadata,
    parse_frontmatter,
)
from tools.lib.journal_files import display_label, is_live_fragment_path
from tools.lib.paths import get_user_data_dir

# v1: current valid day digests are projected (digest/day counts, Digest
# Pointers and Digest Facets sections). The manifest schema version bump plus
# the schema-version freshness check make every tree materialized by the old
# code rebuild cleanly once.
INDEX_B_SCHEMA_VERSION = "m31.index_tree.index_b.v1"
INDEX_B_MANIFEST_SCHEMA_VERSION = "m31.index_tree.index_b.manifest.v1"
INDEX_B_DIR = ".life-index/index-b"
INDEX_B_MANIFEST = "manifest.json"
_MONTH_RE = re.compile(r"^\d{4}-\d{2}$")


@dataclass(frozen=True)
class FacetSpec:
    name: str
    fields: tuple[str, ...]


@dataclass(frozen=True)
class IndexBEntry:
    """One user entry, plus the fingerprint of the exact bytes that were read.

    ``raw_sha256`` is computed from the single read that produced ``metadata``
    and ``title`` — never from a second disk read — so the rendered Markdown and
    the manifest's ``source_hash`` describe the same snapshot (``"missing"``
    when the file could not be read at all).
    """

    rel_path: str
    year: str
    month: str
    date: str
    title: str
    display_label: str
    metadata: dict[str, Any]
    raw_sha256: str = "missing"


@dataclass(frozen=True)
class IndexBDigest:
    """One admitted current day digest, scoped like an entry.

    Exposes ``metadata`` and ``rel_path`` so the entry facet helpers read a
    digest's descriptive fields with the same code paths (one canonical value
    per digest per facet). ``file`` carries the stored revision facts a
    digest pointer reports (``id``, ``revision``, ``written_by``, ``inputs``).
    """

    rel_path: str
    year: str
    month: str
    date: str
    title: str
    display_label: str
    metadata: dict[str, Any]
    file: Any  # tools.digest.admission.AdmittedDigest

    @property
    def input_paths(self) -> list[str]:
        """The rel_paths of the fragments this digest covers."""
        return [str(item.get("path")) for item in self.file.inputs if item.get("path")]

    @property
    def input_count(self) -> int:
        """How many fragments this digest covers."""
        return len(self.file.inputs)


@dataclass(frozen=True)
class IndexBDocSpec:
    key: str
    path: Path
    rel_path: str
    text: str
    entries: tuple[IndexBEntry, ...]
    digests: tuple[IndexBDigest, ...] = ()
    skipped: tuple[dict[str, str], ...] = ()


FACETS: tuple[FacetSpec, ...] = (
    FacetSpec("weather", ("weather",)),
    FacetSpec("location", ("location",)),
    FacetSpec("topic", ("topic", "topics")),
    FacetSpec("project", ("project", "projects")),
    FacetSpec("tag", ("tags", "tag")),
    FacetSpec("people", ("people",)),
)


def _generated_at() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_month(value: str | None, *, fallback: str | None = None) -> str | None:
    if value is None or not value.strip():
        return fallback
    text = value.strip()
    if not _MONTH_RE.match(text):
        raise ValueError(f"month must use YYYY-MM format, got: {value!r}")
    return text


def _entry_in_range(entry: IndexBEntry, date_from: str | None, date_to: str | None) -> bool:
    entry_month = f"{entry.year}-{entry.month}"
    if date_from is not None and entry_month < date_from:
        return False
    if date_to is not None and entry_month > date_to:
        return False
    return True


def _digest_in_range(digest: IndexBDigest, date_from: str | None, date_to: str | None) -> bool:
    digest_month = f"{digest.year}-{digest.month}"
    if date_from is not None and digest_month < date_from:
        return False
    if date_to is not None and digest_month > date_to:
        return False
    return True


def _collect_digests_with_scan(
    date_from: str | None,
    date_to: str | None,
    data_dir: Path | None = None,
) -> tuple[list[IndexBDigest], list[dict[str, str]]]:
    """Collect the scoped admitted day digests plus the archive's skip ledger.

    The one digest enumeration for every Index B projection: the admission
    scan decides which digest files are current valid day digests (placement,
    duplicates, filename day, structural problems); everything else it saw is
    reported in the returned ``digest_skipped`` ledger, which is deliberately
    archive-wide (a misplaced digest has no well-defined scope month) and
    never mixed into the fragment scan's ``exhaustive_reasons``.

    An explicit ``data_dir`` walks that archive's ``Journals/`` and re-anchors
    each digest's ``rel_path`` against it (instead of the environment-resolved
    one), so a caller can audit a specific data dir without touching
    ``os.environ``.
    """
    journals_dir = None if data_dir is None else data_dir / "Journals"
    scan = scan_digest_admission(journals_dir)
    digests = [
        digest
        for digest in (
            _index_b_digest(admitted, data_dir) for admitted in scan.admitted
        )
        if _digest_in_range(digest, date_from, date_to)
    ]
    return digests, [dict(record) for record in scan.skipped]


def _index_b_digest(admitted: AdmittedDigest, data_dir: Path | None = None) -> IndexBDigest:
    return IndexBDigest(
        rel_path=(
            admitted.rel_path
            if data_dir is None
            else safe_relative_path(admitted.path, data_dir)
        ),
        year=admitted.year,
        month=admitted.month,
        date=admitted.date,
        title=admitted.title,
        display_label=admitted.display_label,
        metadata=dict(admitted.metadata),
        file=admitted,
    )


def _parse_frontmatter(path: Path) -> tuple[dict[str, Any], str, str]:
    """Read one entry file once: ``(metadata, body, raw_sha256)``.

    The sha256 is taken from the exact bytes this read decoded, so a caller can
    fingerprint the same snapshot it rendered (a later disk read could see
    different bytes). ``"missing"`` when the file cannot be read at all.
    """
    try:
        raw = path.read_bytes()
    except OSError:
        return {}, "", "missing"
    raw_sha256 = hashlib.sha256(raw).hexdigest()
    try:
        # Universal newlines, exactly like the previous text read: a CRLF file
        # must parse identically while the hash stays the raw bytes' hash.
        text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError:
        return {}, "", raw_sha256
    if not text.startswith("---\n"):
        return {}, "", raw_sha256
    try:
        metadata, body = parse_frontmatter(text)
    except (TypeError, ValueError):
        return {}, "", raw_sha256
    # parse_frontmatter is typed to always return a mapping; the isinstance
    # arm keeps the same defensive shape the old single-dict version had.
    return (metadata, body, raw_sha256) if isinstance(metadata, dict) else ({}, "", raw_sha256)


def _iter_values(value: Any) -> Iterable[str]:
    if isinstance(value, list):
        for item in value:
            text = str(item).strip()
            if text:
                yield text
        return
    text = str(value or "").strip()
    if text:
        yield text


def _raw_facet_values(entry: IndexBEntry | IndexBDigest, spec: FacetSpec) -> list[str]:
    values: list[str] = []
    seen: set[str] = set()
    for field in spec.fields:
        for value in _iter_values(entry.metadata.get(field)):
            if value not in seen:
                seen.add(value)
                values.append(value)
    return values


def _facet_values(
    entry: IndexBEntry | IndexBDigest,
    spec: FacetSpec,
    canonicalizer: FacetCanonicalizer | None = None,
) -> list[str]:
    values: list[str] = []
    seen: set[str] = set()
    for raw_value in _raw_facet_values(entry, spec):
        value = (
            canonicalizer.canonicalize(spec.name, raw_value).value
            if canonicalizer is not None
            else raw_value
        )
        if value and value not in seen:
            seen.add(value)
            values.append(value)
    return values


def _collect_entries_with_scan(
    date_from: str | None,
    date_to: str | None,
    data_dir: Path | None = None,
) -> tuple[list[IndexBEntry], dict[str, Any]]:
    """Collect scoped entries plus this scan's own enumeration facts.

    The returned ``entries`` list is identical to :func:`_collect_entries`; the
    second element reports the collection facts that the ``exhaustive`` flag and
    the unified ``retrieval_coverage.v1`` object are projected from:

    * ``scanned``: the directory walk ran to completion;
    * ``skipped``: one record per candidate silently skipped by the guards
      (``not_a_regular_file`` / ``relative_path_unresolvable`` /
      ``unexpected_path_depth`` / ``resolves_to_non_fragment``).

    Every accepted entry carries the sha256 of the exact bytes this single read
    parsed (``raw_sha256``), so ``_source_hash`` never re-reads the file.

    An explicit ``data_dir`` scans that archive (read-only walk) instead of the
    environment-resolved one; ``None`` keeps the previous behavior exactly.
    """
    resolved_data_dir = data_dir if data_dir is not None else get_user_data_dir()
    journals_dir = resolved_data_dir / "Journals"
    entries: list[IndexBEntry] = []
    skipped: list[dict[str, str]] = []
    for path in sorted(journals_dir.glob("*/*/life-index_*.md")):
        if not path.is_file():
            skipped.append(_skip_record(path, journals_dir, "not_a_regular_file"))
            continue
        # Zero leakage: a fragment-named symlink whose target is a digest or a
        # derived index is not a live entry, so its text never enters Index B.
        if not is_live_fragment_path(path, journals_dir):
            skipped.append(_skip_record(path, journals_dir, "resolves_to_non_fragment"))
            continue
        rel = safe_relative_path(path, data_dir)
        if not rel:
            skipped.append(_skip_record(path, journals_dir, "relative_path_unresolvable"))
            continue
        parts = path.relative_to(journals_dir).parts
        if len(parts) < 3:
            skipped.append(_skip_record(path, journals_dir, "unexpected_path_depth"))
            continue
        year, month = parts[0], parts[1]
        metadata, body, raw_sha256 = _parse_frontmatter(path)
        indexable = normalize_indexable_metadata(metadata) or empty_indexable_metadata()
        # The label comes from the original text, never from notes.
        original = split_fragment_notes(metadata, body).original_text
        entry = IndexBEntry(
            rel_path=rel,
            year=year,
            month=month,
            date=indexable_date(indexable, path),
            title=indexable["title"],
            display_label=display_label(indexable["title"], original, path),
            metadata=metadata,
            raw_sha256=raw_sha256,
        )
        if _entry_in_range(entry, date_from, date_to):
            entries.append(entry)
    return entries, {"scanned": True, "skipped": skipped}


def _skip_record(path: Path, journals_dir: Path, reason: str) -> dict[str, str]:
    try:
        rel = path.relative_to(journals_dir).as_posix()
    except ValueError:
        rel = path.name
    return {"path": rel, "reason": reason}


def _collect_entries(
    date_from: str | None, date_to: str | None, data_dir: Path | None = None
) -> list[IndexBEntry]:
    entries, _scan_facts = _collect_entries_with_scan(date_from, date_to, data_dir)
    return entries


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _source_hash(
    entries: Iterable[IndexBEntry],
    digests: Iterable[IndexBDigest] = (),
    skipped: Iterable[dict[str, str]] = (),
) -> str:
    """Fingerprint one scope's sources from the snapshot already read.

    Entries hash the ``raw_sha256`` their own single read produced and digests
    hash the ``file_sha256`` of the ``AdmittedDigest`` the scan read — there is
    no second disk read, so a file modified between rendering the Markdown and
    writing the manifest can never stamp post-mutation bytes onto pre-mutation
    Markdown. A digest create, a pure metadata rewrite, or a delete still
    invalidates the scope. The skip ledger (path + reason) is hashed too, so a
    file crossing the admitted/skipped boundary in either direction is never
    invisible to freshness.
    """
    digest_obj = hashlib.sha256()
    for entry in sorted(entries, key=lambda item: item.rel_path):
        digest_obj.update(entry.rel_path.encode("utf-8"))
        digest_obj.update(b"\0")
        digest_obj.update(entry.raw_sha256.encode("ascii"))
        digest_obj.update(b"\0")
    for item in sorted(digests, key=lambda item: item.rel_path):
        digest_obj.update(item.rel_path.encode("utf-8"))
        digest_obj.update(b"\0")
        digest_obj.update(str(item.file.file.file_sha256).encode("ascii"))
        digest_obj.update(b"\0")
    for record in sorted(skipped, key=lambda item: (item.get("path", ""), item.get("reason", ""))):
        digest_obj.update(record.get("path", "").encode("utf-8"))
        digest_obj.update(b"\0")
        digest_obj.update(record.get("reason", "").encode("utf-8"))
        digest_obj.update(b"\0")
    return digest_obj.hexdigest()


def _valid_calendar_dates(dates: Iterable[str]) -> set[str]:
    """The subset of ``YYYY-MM-DD`` strings that are real calendar dates."""
    valid: set[str] = set()
    for value in dates:
        try:
            date.fromisoformat(value)
        except (TypeError, ValueError):
            continue
        valid.add(value)
    return valid


def _entry_dates(entries: Iterable[IndexBEntry]) -> set[str]:
    return _valid_calendar_dates(entry.date for entry in entries)


def _digest_dates(digests: Iterable[IndexBDigest]) -> set[str]:
    return _valid_calendar_dates(digest.date for digest in digests)


def _day_count(entries: Iterable[IndexBEntry], digests: Iterable[IndexBDigest]) -> int:
    """Distinct calendar dates across user entries and admitted digests."""
    return len(_entry_dates(entries) | _digest_dates(digests))


def _escape_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ").strip()


def _doc_rel(*parts: str) -> str:
    return "/".join((INDEX_B_DIR, *parts))


def _frontmatter(
    scope: str,
    date_from: str | None,
    date_to: str | None,
    count: int,
    digest_count: int,
    day_count: int,
) -> str:
    lines = [
        "---",
        f"schema_version: {INDEX_B_SCHEMA_VERSION}",
        "generator: life-index index-tree materialize",
        f"scope: {scope}",
        f"entry_count: {count}",
        f"digest_count: {digest_count}",
        f"day_count: {day_count}",
    ]
    if date_from:
        lines.append(f"date_from: {date_from}")
    if date_to:
        lines.append(f"date_to: {date_to}")
    lines.extend(["---", ""])
    return "\n".join(lines)


def _facet_markdown(entries: list[IndexBEntry], canonicalizer: FacetCanonicalizer) -> str:
    lines = ["## Facets", ""]
    for spec in FACETS:
        buckets: dict[str, list[str]] = defaultdict(list)
        for entry in entries:
            for value in _facet_values(entry, spec, canonicalizer):
                buckets[value].append(entry.rel_path)
        lines.extend([f"### {spec.name}", "", "| value | count | pointers |", "|---|---:|---|"])
        if not buckets:
            lines.append("| (none) | 0 | |")
        else:
            counts = Counter({value: len(paths) for value, paths in buckets.items()})
            for value, count in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
                pointers = ", ".join(sorted(buckets[value]))
                lines.append(f"| {_escape_cell(value)} | {count} | {_escape_cell(pointers)} |")
        lines.append("")
    return "\n".join(lines)


def _entry_pointer_markdown(entries: list[IndexBEntry]) -> str:
    lines = ["## Entry Pointers", "", "| date | title | path |", "|---|---|---|"]
    if not entries:
        lines.append("| (none) | | |")
    for entry in entries:
        lines.append(
            f"| {_escape_cell(entry.date)} | {_escape_cell(entry.display_label)} | "
            f"{_escape_cell(entry.rel_path)} |"
        )
    lines.append("")
    return "\n".join(lines)


def _digest_pointer_markdown(digests: list[IndexBDigest]) -> str:
    """The month doc's ``## Digest Pointers`` table (admitted digests only)."""
    lines = [
        "## Digest Pointers",
        "",
        "| date | label | path | inputs |",
        "|---|---|---|---:|",
    ]
    if not digests:
        lines.append("| (none) | | | 0 |")
    for digest in digests:
        lines.append(
            f"| {_escape_cell(digest.date)} | {_escape_cell(digest.display_label)} | "
            f"{_escape_cell(digest.rel_path)} | {digest.input_count} |"
        )
    lines.append("")
    return "\n".join(lines)


def _digest_facet_markdown(digests: list[IndexBDigest], canonicalizer: FacetCanonicalizer) -> str:
    """The month doc's ``## Digest Facets`` tables, separate from entry facets.

    Each admitted digest contributes each of its canonical facet values at
    most once, regardless of how many fragments it covers.
    """
    lines = ["## Digest Facets", ""]
    for spec in FACETS:
        buckets: dict[str, list[str]] = defaultdict(list)
        for digest in digests:
            for value in _facet_values(digest, spec, canonicalizer):
                buckets[value].append(digest.rel_path)
        lines.extend([f"### {spec.name}", "", "| value | count | pointers |", "|---|---:|---|"])
        if not buckets:
            lines.append("| (none) | 0 | |")
        else:
            counts = Counter({value: len(paths) for value, paths in buckets.items()})
            for value, count in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
                pointers = ", ".join(sorted(buckets[value]))
                lines.append(f"| {_escape_cell(value)} | {count} | {_escape_cell(pointers)} |")
        lines.append("")
    return "\n".join(lines)


def _root_doc(
    entries: list[IndexBEntry],
    digests: list[IndexBDigest],
    years: dict[str, list[IndexBEntry]],
    digests_by_year: dict[str, list[IndexBDigest]],
    date_from: str | None,
    date_to: str | None,
    canonicalizer: FacetCanonicalizer,
) -> str:
    lines = [
        _frontmatter(
            "root", date_from, date_to, len(entries), len(digests), _day_count(entries, digests)
        ),
        "# Index B Root Navigation",
        "",
        "Deterministic, rebuildable facet navigation. It is not a summary and does not "
        "replace journal evidence.",
        "",
        "## Child Nodes",
        "",
        "| year | count | digests | doc |",
        "|---|---:|---:|---|",
    ]
    for year, year_entries in sorted(years.items()):
        lines.append(
            f"| {year} | {len(year_entries)} | {len(digests_by_year.get(year, []))} | "
            f"{_doc_rel('Journals', year, 'index.md')} |"
        )
    if not years:
        lines.append("| (none) | 0 | 0 | |")
    lines.extend(["", _facet_markdown(entries, canonicalizer)])
    return "\n".join(lines).rstrip() + "\n"


def _year_doc(
    year: str,
    entries: list[IndexBEntry],
    digests: list[IndexBDigest],
    months: dict[str, list[IndexBEntry]],
    digests_by_month: dict[str, list[IndexBDigest]],
    date_from: str | None,
    date_to: str | None,
    canonicalizer: FacetCanonicalizer,
) -> str:
    lines = [
        _frontmatter(
            f"year:{year}",
            date_from,
            date_to,
            len(entries),
            len(digests),
            _day_count(entries, digests),
        ),
        f"# Index B Year {year}",
        "",
        "## Child Nodes",
        "",
        "| month | count | digests | doc |",
        "|---|---:|---:|---|",
    ]
    for month, month_entries in sorted(months.items()):
        lines.append(
            f"| {year}-{month} | {len(month_entries)} | {len(digests_by_month.get(month, []))} | "
            f"{_doc_rel('Journals', year, month, 'index.md')} |"
        )
    if not months:
        lines.append("| (none) | 0 | 0 | |")
    lines.extend(["", _facet_markdown(entries, canonicalizer)])
    return "\n".join(lines).rstrip() + "\n"


def _month_doc(
    year: str,
    month: str,
    entries: list[IndexBEntry],
    digests: list[IndexBDigest],
    date_from: str | None,
    date_to: str | None,
    canonicalizer: FacetCanonicalizer,
) -> str:
    lines = [
        _frontmatter(
            f"month:{year}-{month}",
            date_from,
            date_to,
            len(entries),
            len(digests),
            _day_count(entries, digests),
        ),
        f"# Index B Month {year}-{month}",
        "",
        _entry_pointer_markdown(entries),
        _digest_pointer_markdown(digests),
        _digest_facet_markdown(digests, canonicalizer),
        _facet_markdown(entries, canonicalizer),
    ]
    return "\n".join(lines).rstrip() + "\n"


def _write_text(path: Path, text: str, *, dry_run: bool) -> None:
    if dry_run:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    # A per-call unique sibling temp name: two concurrent writers publishing
    # the same doc must never collide on a fixed ``.tmp`` path (one writer's
    # replace would then swap in the other's half-written bytes).
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp_path.write_text(text, encoding="utf-8")
        tmp_path.replace(path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp_path.unlink()
        raise


def _build_doc_specs(
    *,
    data_dir: Path,
    output_dir: Path,
    entries: list[IndexBEntry],
    digests: list[IndexBDigest],
    digest_skipped: list[dict[str, str]],
    years: dict[str, list[IndexBEntry]],
    months_by_year: dict[str, dict[str, list[IndexBEntry]]],
    date_from: str | None,
    date_to: str | None,
    canonicalizer: FacetCanonicalizer,
) -> list[IndexBDocSpec]:
    specs: list[IndexBDocSpec] = []

    # Digest scope seeding happens BEFORE the root doc renders, so a year (and
    # month) holding only admitted digests is already a child node of the root
    # navigation document.
    digests_by_year: dict[str, list[IndexBDigest]] = defaultdict(list)
    digests_by_month: dict[str, dict[str, list[IndexBDigest]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for digest in digests:
        digests_by_year[digest.year].append(digest)
        digests_by_month[digest.year][digest.month].append(digest)
        # A month (and its year) holding only digests still materializes a
        # doc, so digest-only months stay navigable.
        years.setdefault(digest.year, [])
        months_by_year[digest.year].setdefault(digest.month, [])

    root_path = output_dir / "INDEX.md"
    root_text = _root_doc(
        entries, digests, years, digests_by_year, date_from, date_to, canonicalizer
    )
    specs.append(
        IndexBDocSpec(
            key="root",
            path=root_path,
            rel_path=safe_relative_path(root_path, data_dir),
            text=root_text,
            entries=tuple(entries),
            digests=tuple(digests),
            skipped=tuple(digest_skipped),
        )
    )

    for year, year_entries in sorted(years.items()):
        year_digests = digests_by_year[year]
        year_path = output_dir / "Journals" / year / "index.md"
        year_text = _year_doc(
            year,
            year_entries,
            year_digests,
            months_by_year[year],
            digests_by_month[year],
            date_from,
            date_to,
            canonicalizer,
        )
        specs.append(
            IndexBDocSpec(
                key=f"year:{year}",
                path=year_path,
                rel_path=safe_relative_path(year_path, data_dir),
                text=year_text,
                entries=tuple(year_entries),
                digests=tuple(year_digests),
                skipped=tuple(digest_skipped),
            )
        )
        for month, month_entries in sorted(months_by_year[year].items()):
            month_digests = digests_by_month[year][month]
            month_path = output_dir / "Journals" / year / month / "index.md"
            month_text = _month_doc(
                year,
                month,
                month_entries,
                month_digests,
                date_from,
                date_to,
                canonicalizer,
            )
            specs.append(
                IndexBDocSpec(
                    key=f"month:{year}-{month}",
                    path=month_path,
                    rel_path=safe_relative_path(month_path, data_dir),
                    text=month_text,
                    entries=tuple(month_entries),
                    digests=tuple(month_digests),
                    skipped=tuple(digest_skipped),
                )
            )
    return specs


def _manifest_path(data_dir: Path) -> Path:
    return data_dir / INDEX_B_DIR / INDEX_B_MANIFEST


def _scope_in_range(scope_key: str, date_from: str | None, date_to: str | None) -> bool:
    """Whether one Index B scope key falls within ``[date_from, date_to]``.

    Narrowing a query/materialization window must not treat still-valid scopes
    outside that window as deleted sources.
    """
    if scope_key == "root":
        return True
    if scope_key.startswith("month:"):
        month_str = scope_key[len("month:") :]
        if date_from is not None and month_str < date_from:
            return False
        if date_to is not None and month_str > date_to:
            return False
        return True
    if scope_key.startswith("year:"):
        year_str = scope_key[len("year:") :]
        if date_from is not None and year_str < date_from[:4]:
            return False
        if date_to is not None and year_str > date_to[:4]:
            return False
        return True
    return True


def _scope_fully_in_window(scope_key: str, date_from: str | None, date_to: str | None) -> bool:
    """Whether one scope's document is entirely derivable from the window.

    A month doc only covers its own month, so any window covering the month
    fully re-derives it. A year doc summarizes every month of its year and the
    root doc summarizes the whole archive, so they are only re-derivable when
    the window spans them completely (years: all twelve months; root: never).
    """
    if scope_key == "root":
        return False
    if scope_key.startswith("month:"):
        return True
    if scope_key.startswith("year:"):
        year = scope_key[len("year:") :]
        if date_from is not None and f"{year}-01" < date_from:
            return False
        if date_to is not None and f"{year}-12" > date_to:
            return False
        return True
    return True


def _scope_owned_by_window(scope_key: str, date_from: str | None, date_to: str | None) -> bool:
    """Whether a full-archive manifest may hand one scope record to the window.

    When a scoped materialization merges into a full-archive manifest, only
    the records whose documents the window fully spans may be refreshed or
    dropped: months inside the window (each month doc is atomic), and years
    whose every month the window covers. Root records, partially-covered year
    records, and out-of-window records keep the archive's own values.
    """
    if scope_key == "root":
        return False
    if scope_key.startswith("month:"):
        return _scope_in_range(scope_key, date_from, date_to)
    if scope_key.startswith("year:"):
        return _scope_fully_in_window(scope_key, date_from, date_to)
    return False


def _unlink_obsolete_scope_docs(
    data_dir: Path,
    manifest: dict[str, Any] | None,
    removed_scopes: Iterable[str],
    *,
    dry_run: bool,
) -> tuple[list[str], set[str]]:
    """Remove the Index B docs of scopes the current sources no longer produce.

    Only a doc path the previous manifest itself recorded is a candidate, and
    only inside ``.life-index/index-b/`` (never the manifest, never a user
    file): an obsolete year/month doc left on disk would otherwise keep serving
    stale pointers while ``freshness`` reported the scope removed. Returns
    ``(unlinked_rel_paths, failed_scope_keys)``; any scope whose file could not
    be unlinked stays tracked in the new manifest so the next freshness/ensure
    pass still sees it as stale and retries cleanup.
    """
    if manifest is None:
        return [], set()
    scopes = manifest.get("scopes")
    if not isinstance(scopes, dict):
        return [], set()
    root = (data_dir / INDEX_B_DIR).resolve()
    unlinked: list[str] = []
    failed_keys: set[str] = set()
    for key in sorted(removed_scopes):
        record = scopes.get(key)
        doc_rel = record.get("doc") if isinstance(record, dict) else None
        if not isinstance(doc_rel, str) or not doc_rel:
            continue
        target = data_dir / doc_rel
        try:
            resolved = target.resolve()
            resolved.relative_to(root)
        except (OSError, ValueError):
            continue
        if resolved.name == INDEX_B_MANIFEST:
            continue
        if not target.is_file():
            continue
        if not dry_run:
            try:
                target.unlink()
            except OSError:
                failed_keys.add(key)
                continue
        unlinked.append(doc_rel)
    return unlinked, failed_keys


def _read_manifest(data_dir: Path) -> dict[str, Any] | None:
    path = _manifest_path(data_dir)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _build_manifest(
    *,
    data_dir: Path,
    date_from: str | None,
    date_to: str | None,
    specs: list[IndexBDocSpec],
    canonicalizer: FacetCanonicalizer,
) -> dict[str, Any]:
    scopes: dict[str, dict[str, Any]] = {}
    for spec in specs:
        scopes[spec.key] = {
            "doc": spec.rel_path,
            "entry_count": len(spec.entries),
            "digest_count": len(spec.digests),
            "day_count": _day_count(spec.entries, spec.digests),
            "source_hash": _source_hash(spec.entries, spec.digests, spec.skipped),
            "canonicalization_hash": canonicalizer.canonicalization_hash,
            "doc_hash": _sha256_text(spec.text),
        }
    return {
        "schema_version": INDEX_B_MANIFEST_SCHEMA_VERSION,
        "generated_at": _generated_at(),
        "artifact": "index-b",
        "date_from": date_from,
        "date_to": date_to,
        "scopes": scopes,
    }


def _compare_freshness(
    *,
    data_dir: Path,
    date_from: str | None,
    date_to: str | None,
    specs: list[IndexBDocSpec],
    canonicalizer: FacetCanonicalizer,
    manifest: dict[str, Any] | None,
) -> dict[str, Any]:
    expected_keys = {spec.key for spec in specs}
    stale_scopes: list[str] = []
    fresh_scopes: list[str] = []
    reasons: dict[str, str] = {}

    scopes = manifest.get("scopes", {}) if manifest else {}
    if not isinstance(scopes, dict):
        scopes = {}

    # A full-archive manifest covers every window in the archive, so a scoped
    # check reading one is never a range mismatch. The reverse (a full-archive
    # check reading a narrowed manifest) stays stale.
    request_is_scoped = date_from is not None or date_to is not None
    manifest_is_full_archive = bool(
        manifest is not None
        and manifest.get("date_from") is None
        and manifest.get("date_to") is None
    )

    for spec in specs:
        recorded = scopes.get(spec.key)
        reason = ""
        if manifest is None:
            reason = "manifest_missing"
        elif (
            manifest.get("date_from") != date_from or manifest.get("date_to") != date_to
        ) and not (request_is_scoped and manifest_is_full_archive):
            reason = "range_mismatch"
        elif manifest.get("schema_version") != INDEX_B_MANIFEST_SCHEMA_VERSION:
            reason = "schema_version_mismatch"
        elif not isinstance(recorded, dict):
            reason = "scope_missing"
        elif not spec.path.exists():
            reason = "doc_missing"
        elif (
            request_is_scoped
            and manifest_is_full_archive
            and not _scope_fully_in_window(spec.key, date_from, date_to)
        ):
            # The root doc and a partially-covered year doc summarize sources
            # beyond the window, so the scoped run cannot re-derive them: the
            # full-archive record itself stands (its presence, the manifest
            # schema version and the doc's existence were just verified).
            pass
        elif recorded.get("source_hash") != _source_hash(spec.entries, spec.digests, spec.skipped):
            reason = "source_hash_mismatch"
        elif recorded.get("canonicalization_hash") != canonicalizer.canonicalization_hash:
            reason = "canonicalization_hash_mismatch"
        elif request_is_scoped and manifest_is_full_archive:
            try:
                on_disk_hash = _sha256_text(spec.path.read_text(encoding="utf-8"))
            except OSError:
                reason = "doc_missing"
            else:
                if recorded.get("doc_hash") != on_disk_hash:
                    reason = "doc_hash_mismatch"
        elif recorded.get("doc_hash") != _sha256_text(spec.text):
            reason = "doc_hash_mismatch"

        if reason:
            stale_scopes.append(spec.key)
            reasons[spec.key] = reason
        else:
            fresh_scopes.append(spec.key)

    # Only scopes inside the requested [date_from, date_to] range whose
    # sources are genuinely gone count as removed_scopes: narrowing a query
    # window must never mark valid out-of-range materialized scopes for
    # deletion.
    removed_scopes = sorted(
        key for key in (set(scopes) - expected_keys) if _scope_in_range(key, date_from, date_to)
    )
    for key in removed_scopes:
        stale_scopes.append(key)
        reasons[key] = "scope_removed"
    return {
        "fresh": not stale_scopes and not removed_scopes,
        "stale_scopes": stale_scopes,
        "fresh_scopes": fresh_scopes,
        "removed_scopes": removed_scopes,
        "reasons": reasons,
        "manifest_present": manifest is not None,
    }


def _plan_materialization(
    date_from: str | None,
    date_to: str | None,
    data_dir: Path | None = None,
) -> tuple[
    Path,
    Path,
    list[IndexBEntry],
    list[IndexBDigest],
    list[dict[str, str]],
    dict[str, list[IndexBEntry]],
    dict[str, dict[str, list[IndexBEntry]]],
    list[IndexBDocSpec],
    FacetCanonicalizer,
]:
    """Plan one Index B build without writing anything.

    ``data_dir`` pins the archive being read (journal walk, digest admission,
    manifest location, canonicalizer source) so a caller can plan against a
    specific data dir without mutating ``os.environ``; ``None`` reads the
    environment-resolved data dir exactly as before.
    """
    resolved_data_dir = data_dir if data_dir is not None else get_user_data_dir()
    output_dir = resolved_data_dir / INDEX_B_DIR
    canonicalizer = load_facet_canonicalizer(resolved_data_dir)
    entries = _collect_entries(date_from, date_to, resolved_data_dir)
    digests, digest_skipped = _collect_digests_with_scan(date_from, date_to, resolved_data_dir)
    years: dict[str, list[IndexBEntry]] = defaultdict(list)
    months_by_year: dict[str, dict[str, list[IndexBEntry]]] = defaultdict(lambda: defaultdict(list))
    for entry in entries:
        years[entry.year].append(entry)
        months_by_year[entry.year][entry.month].append(entry)
    specs = _build_doc_specs(
        data_dir=resolved_data_dir,
        output_dir=output_dir,
        entries=entries,
        digests=digests,
        digest_skipped=digest_skipped,
        years=years,
        months_by_year=months_by_year,
        date_from=date_from,
        date_to=date_to,
        canonicalizer=canonicalizer,
    )
    return (
        resolved_data_dir,
        output_dir,
        entries,
        digests,
        digest_skipped,
        years,
        months_by_year,
        specs,
        canonicalizer,
    )


def build_materialize_payload(
    *,
    date_from: str | None = None,
    date_to: str | None = None,
    dry_run: bool = False,
    incremental: bool = False,
) -> dict[str, Any]:
    """Build and optionally write deterministic Index B navigation docs."""
    start = _parse_month(date_from)
    end = _parse_month(date_to, fallback=start)
    if start is not None and end is not None and end < start:
        raise ValueError("--to must be greater than or equal to --from")

    (
        data_dir,
        _output_dir,
        entries,
        digests,
        digest_skipped,
        years,
        months_by_year,
        specs,
        canonicalizer,
    ) = _plan_materialization(start, end)
    manifest = _read_manifest(data_dir)
    freshness = _compare_freshness(
        data_dir=data_dir,
        date_from=start,
        date_to=end,
        specs=specs,
        canonicalizer=canonicalizer,
        manifest=manifest,
    )
    stale_scope_set = set(freshness["stale_scopes"])

    # A scoped materialization running against an on-disk full-archive manifest
    # must never narrow that manifest's declared window or drop its
    # out-of-window scope records, and writing the scoped root doc would
    # misrepresent the full archive with narrowed totals. Only month scopes
    # and year scopes the window fully spans are rewritten; everything else
    # (root doc, partial-year docs, out-of-window scope records) is preserved.
    merge_into_full_archive = bool(
        (start is not None or end is not None)
        and manifest is not None
        and manifest.get("date_from") is None
        and manifest.get("date_to") is None
        and isinstance(manifest.get("scopes"), dict)
    )
    writable_specs = (
        [spec for spec in specs if _scope_fully_in_window(spec.key, start, end)]
        if merge_into_full_archive
        else specs
    )
    if merge_into_full_archive:
        # Re-render merged scopes with full-archive headers (None/None) so a
        # subsequent full-archive freshness check sees an exact doc_hash match.
        full_header_specs = _build_doc_specs(
            data_dir=data_dir,
            output_dir=_output_dir,
            entries=entries,
            digests=digests,
            digest_skipped=digest_skipped,
            years=years,
            months_by_year=months_by_year,
            date_from=None,
            date_to=None,
            canonicalizer=canonicalizer,
        )
        full_by_key = {spec.key: spec for spec in full_header_specs}
        writable_specs = [full_by_key.get(spec.key, spec) for spec in writable_specs]
        specs = [
            (
                full_by_key.get(spec.key, spec)
                if _scope_owned_by_window(spec.key, start, end)
                else spec
            )
            for spec in specs
        ]

    written_docs: list[str] = []
    skipped_fresh_docs: list[str] = []

    for spec in writable_specs:
        if incremental and spec.key not in stale_scope_set:
            skipped_fresh_docs.append(spec.rel_path)
            continue
        _write_text(spec.path, spec.text, dry_run=dry_run)
        written_docs.append(spec.rel_path)

    # A scope inside the current window whose sources are gone (the deleted
    # last digest of a digest-only month, say) has its obsolete Index B doc
    # removed, so no stale pointers stay readable on disk. Any scope whose
    # unlink failed stays recorded in the new manifest so the next freshness /
    # ensure check still sees it as stale and retries cleanup. When merging
    # into a full-archive manifest, the scoped run may only clean up scopes
    # its window fully spans: a partially-covered year doc still serves the
    # archive and must never be unlinked by a narrowed run.
    removable_scopes = [
        key
        for key in freshness["removed_scopes"]
        if not merge_into_full_archive or _scope_owned_by_window(key, start, end)
    ]
    unlinked_docs, failed_cleanup_scopes = _unlink_obsolete_scope_docs(
        data_dir, manifest, removable_scopes, dry_run=dry_run
    )

    new_manifest = _build_manifest(
        data_dir=data_dir,
        date_from=start,
        date_to=end,
        specs=specs,
        canonicalizer=canonicalizer,
    )
    if (
        merge_into_full_archive
        and manifest is not None
        and isinstance(manifest.get("scopes"), dict)
    ):
        # Merge the narrowed run's records into the archive's own scope map:
        # the window stays None/None, untouched out-of-window records survive,
        # and the skipped root record keeps describing the root doc on disk.
        # Only records the window fully spans are refreshed (or dropped when
        # this run no longer produces them — their docs were unlinked above).
        prev_scopes: dict[str, Any] = manifest["scopes"]
        merged_scopes: dict[str, Any] = dict(prev_scopes)
        for key in list(merged_scopes):
            if _scope_owned_by_window(key, start, end) and key not in new_manifest["scopes"]:
                merged_scopes.pop(key)
        for key, record in new_manifest["scopes"].items():
            if _scope_owned_by_window(key, start, end):
                merged_scopes[key] = record
        new_manifest["scopes"] = merged_scopes
        new_manifest["date_from"] = None
        new_manifest["date_to"] = None
    if manifest is not None and isinstance(manifest.get("scopes"), dict):
        prev_scopes = manifest["scopes"]
        for key in sorted(failed_cleanup_scopes):
            if key in prev_scopes and key not in new_manifest["scopes"]:
                new_manifest["scopes"][key] = prev_scopes[key]
    manifest_path = _manifest_path(data_dir)
    if not dry_run:
        _write_text(
            manifest_path,
            json.dumps(new_manifest, ensure_ascii=False, indent=2) + "\n",
            dry_run=False,
        )
    written_docs.append(safe_relative_path(manifest_path, data_dir))

    return {
        "truth_source": "journals",
        "artifact": "index-b",
        "schema_version": INDEX_B_SCHEMA_VERSION,
        "generated_at": _generated_at(),
        "output_dir": INDEX_B_DIR,
        "date_from": start,
        "date_to": end,
        "entry_count": len(entries),
        "digest_count": len(digests),
        "day_count": _day_count(entries, digests),
        "digest_skipped": digest_skipped,
        "year_count": len(years),
        "month_count": sum(len(months) for months in months_by_year.values()),
        "facets": [spec.name for spec in FACETS],
        "canonicalization": canonicalizer.to_payload(),
        "written_docs": written_docs,
        "unlinked_docs": unlinked_docs,
        "skipped_fresh_docs": skipped_fresh_docs,
        "incremental": incremental,
        "freshness_before": freshness,
        "dry_run": dry_run,
    }


def build_freshness_payload(
    *,
    date_from: str | None = None,
    date_to: str | None = None,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    """Return deterministic Index B freshness status for the selected range.

    Strictly physically read-only: the check only walks ``Journals/``, reads
    the digest files and reads the existing manifest — it never writes to disk
    and never mutates ``os.environ``. An explicit ``data_dir`` targets that
    archive (journal walk, digest admission, manifest, canonicalizer) so a
    caller such as ``maintenance audit`` can check a specific data dir safely
    and thread-safely; ``None`` keeps the previous environment-resolved
    behavior exactly.
    """
    start = _parse_month(date_from)
    end = _parse_month(date_to, fallback=start)
    if start is not None and end is not None and end < start:
        raise ValueError("--to must be greater than or equal to --from")

    (
        data_dir,
        _output_dir,
        entries,
        digests,
        digest_skipped,
        years,
        months_by_year,
        specs,
        canonicalizer,
    ) = _plan_materialization(start, end, data_dir)
    freshness = _compare_freshness(
        data_dir=data_dir,
        date_from=start,
        date_to=end,
        specs=specs,
        canonicalizer=canonicalizer,
        manifest=_read_manifest(data_dir),
    )
    return {
        "truth_source": "journals",
        "artifact": "index-b",
        "schema_version": INDEX_B_MANIFEST_SCHEMA_VERSION,
        "date_from": start,
        "date_to": end,
        "entry_count": len(entries),
        "digest_count": len(digests),
        "day_count": _day_count(entries, digests),
        "digest_skipped": digest_skipped,
        "year_count": len(years),
        "month_count": sum(len(months) for months in months_by_year.values()),
        "canonicalization": canonicalizer.to_payload(),
        **freshness,
    }


def _fallback_entries(entries: list[IndexBEntry]) -> list[dict[str, str]]:
    return [
        {
            "date": entry.date,
            "title": entry.title,
            "display_label": entry.display_label,
            "path": entry.rel_path,
        }
        for entry in entries
    ]


def build_ensure_payload(
    *,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    """Ensure Index B is fresh, falling back to journal pointers if refresh fails."""
    start = _parse_month(date_from)
    end = _parse_month(date_to, fallback=start)
    if start is not None and end is not None and end < start:
        raise ValueError("--to must be greater than or equal to --from")

    freshness = build_freshness_payload(date_from=start, date_to=end)
    if freshness["fresh"]:
        return {
            "source": "index-b",
            "artifact": "index-b",
            "date_from": start,
            "date_to": end,
            "freshness": freshness,
            "fallback": {"used": False, "reason": None},
        }

    try:
        materialized = build_materialize_payload(date_from=start, date_to=end, incremental=True)
        refreshed = build_freshness_payload(date_from=start, date_to=end)
        return {
            "source": "index-b",
            "artifact": "index-b",
            "date_from": start,
            "date_to": end,
            "freshness_before": freshness,
            "freshness": refreshed,
            "materialized": materialized,
            "fallback": {"used": False, "reason": None},
        }
    except Exception as exc:
        entries = _collect_entries(start, end)
        return {
            "source": "journals",
            "artifact": "index-b-fallback",
            "date_from": start,
            "date_to": end,
            "entry_count": len(entries),
            "entries": _fallback_entries(entries),
            "freshness_before": freshness,
            "fallback": {"used": True, "reason": str(exc)},
        }
