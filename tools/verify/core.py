#!/usr/bin/env python3
"""Life Index - Verify Command Core Logic."""

from __future__ import annotations

import re
import sqlite3
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from ..lib.attachment import attachment_reference_paths, normalize_attachment_entries
from ..lib.attachment_links import (  # noqa: F401
    ATTACHMENT_REF_PATTERN,
    extract_body_attachment_refs,
)
from ..lib.entry_id import classify_stored_entry_id
from ..lib.fragment_notes import split_fragment_notes
from ..lib.frontmatter import get_required_fields, parse_frontmatter, parse_journal_file
from ..lib.journal_files import (
    JournalFileKind,
    classify_journal_path,
    digest_date_from_filename,
    iter_journal_files,
    iter_journal_files_of_kind,
)
from ..lib.path_contract import build_journal_path_fields
from ..lib.paths import get_by_topic_dir, get_journals_dir, get_user_data_dir
from ..lib.relation_audit import audit_related_entries
from ..digest.files import DigestFileReadError, read_digest_file
from ..lib.c8_documents import C8_DOCUMENTS, DocumentSpec
from ..steward.files import StewardFileReadError, read_steward_file


@dataclass
class CheckResult:
    """Result of a single check."""

    name: str
    status: str  # ok, warning, error
    count: int = 0
    issues: List[str] = field(default_factory=list)


# The one body-attachment/Markdown-link grammar lives in
# ``tools.lib.attachment_links``; this module imports (and re-exports)
# ``ATTACHMENT_REF_PATTERN`` from there so ``verify`` and the Data Doctor
# audit can never disagree about what an attachment reference is.
TOPIC_LINK_PATTERN = re.compile(r"\((?P<path>Journals/[^)]+\.md)\)")

# One repair sentence per failing check. A check without an entry is reported
# as needing a human look; no command repairs bad frontmatter or a missing
# attachment file.
_CHECK_SUGGESTIONS = {
    "fts_consistency": "Run 'life-index index --rebuild' to rebuild the search index.",
    "topic_consistency": (
        "Run 'life-index generate-index --rebuild' to rebuild the generated indexes."
    ),
    "entry_ids": (
        "Run 'life-index migrate' to assign missing entry ids; malformed or duplicate "
        "entry ids need a look by the user or host agent."
    ),
}
_LOOK_SUGGESTION = "The {name} issues need a look by the user or host agent."


def _collect_journal_files() -> List[Path]:
    journals_dir = get_journals_dir()
    if not journals_dir.exists():
        return []
    return [
        f
        for f in journals_dir.rglob("life-index_*.md")
        if ".revisions" not in f.relative_to(journals_dir).parts
        and not f.name.startswith("monthly_")
        and not f.name.startswith("yearly_")
    ]


def _rel_path(file_path: Path) -> str:
    return build_journal_path_fields(
        file_path,
        journals_dir=get_journals_dir(),
        user_data_dir=get_user_data_dir(),
    )["rel_path"]


_KNOWN_FRONTMATTER_KINDS = frozenset(kind.value for kind in JournalFileKind)


def _required_fields_for(file_path: Path) -> List[str]:
    """Required frontmatter fields for the kind of file this is (schema SSOT).

    The file name decides the kind; the field list comes from the one
    ``get_required_fields`` rule. A file whose name is not a fragment has no
    required-fields rule in this package, so it gets no required-field check.
    """
    try:
        return get_required_fields(classify_journal_path(file_path))
    except ValueError:
        return []


def _frontmatter_kind_issue(metadata: Dict[str, Any], file_path: Path) -> str | None:
    """Warning text when a declared frontmatter ``kind`` disagrees with the file name.

    The file name decides the kind; a declared ``kind`` that is not a known
    value, or that differs from the file-name kind, is reported. No reader
    changes behaviour because of the declared value.
    """
    declared = metadata.get("kind")
    if declared is None or (isinstance(declared, str) and not declared.strip()):
        return None
    declared_text = str(declared).strip()
    if declared_text not in _KNOWN_FRONTMATTER_KINDS:
        return (
            f"{file_path.name}: unknown frontmatter kind {declared_text!r} "
            f"(expected one of {sorted(_KNOWN_FRONTMATTER_KINDS)})"
        )
    filename_kind = classify_journal_path(file_path)
    if declared_text != filename_kind.value:
        return (
            f"{file_path.name}: frontmatter kind {declared_text!r} does not match "
            f"filename kind {filename_kind.value!r}"
        )
    return None


def _notes_region_issue(file_path: Path) -> str | None:
    """Warning text when the file's notes region breaks the stored-form grammar.

    Decided by the one shared notes grammar
    (``tools.lib.fragment_notes.split_fragment_notes``): a malformed region is
    reported (``fragment note`` also refuses to append after it); a well-formed
    one — and a file without notes — is not an issue.
    """
    try:
        content = file_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    metadata, body = parse_frontmatter(content)
    if split_fragment_notes(metadata, body).malformed:
        return f"{file_path.name}: malformed notes region"
    return None


def _entry_id_check() -> Dict[str, Any]:
    """The identity check over live entry files (rules: ARCHITECTURE, *Entry identity*).

    Live entry files only. A malformed id is an issue naming the file; a
    duplicated id is one issue naming every file that carries it. An entry
    without an id is not an integrity defect — the archive simply has not
    been migrated yet — so it is reported as ``without_id`` (the count) and a
    ``note`` naming the fix (``migrate``), never as an issue: it does not
    make ``verify`` fail. Nothing is ever changed here.
    """
    check = CheckResult(name="entry_ids", status="ok", count=0)
    missing: list[Path] = []
    malformed: list[Path] = []
    by_id: dict[str, list[str]] = {}
    for file_path in iter_journal_files(get_journals_dir()):
        try:
            content = file_path.read_text(encoding="utf-8")
            metadata, _body = parse_frontmatter(content)
        except (OSError, UnicodeDecodeError):
            continue
        state = classify_stored_entry_id(metadata.get("id"))
        if state == "valid":
            check.count += 1
            stored_id = str(metadata["id"])
            by_id.setdefault(stored_id, []).append(_rel_path(file_path))
        elif state == "malformed":
            malformed.append(file_path)
        else:
            missing.append(file_path)
    for file_path in malformed:
        check.status = "warning"
        check.issues.append(f"{_rel_path(file_path)}: malformed entry id")
    for stored_id, rel_paths in sorted(by_id.items()):
        if len(rel_paths) > 1:
            check.status = "warning"
            check.issues.append(f"duplicate entry id {stored_id}: " + ", ".join(sorted(rel_paths)))
    entry: Dict[str, Any] = asdict(check)
    entry["without_id"] = len(missing)
    if missing:
        entry["note"] = (
            f"{len(missing)} entry file(s) have no id; run `life-index migrate` to assign one"
        )
    return entry


def _collect_digest_files() -> List[Path]:
    """Live day-digest files of the journals tree (never stored revisions).

    The shared enumerator yields the ``digest`` kind and skips dot-directories,
    so nothing under ``.revisions/`` is ever counted as a digest.
    """
    journals_dir = get_journals_dir()
    if not journals_dir.exists():
        return []
    return list(iter_journal_files_of_kind(journals_dir, (JournalFileKind.DIGEST,)))


def _digest_check() -> tuple[Dict[str, Any], int]:
    """The day-digest integrity check (rules: ARCHITECTURE, *Day digest stored form*).

    One issue per digest file the shared digest rule refuses: a name that is not
    ``digest_YYYY-MM-DD.md``, unreadable bytes, or any of the ``E0905``
    structural problems (closed key set including the nine optional descriptive
    fields with their per-field shapes, ``kind``/``level``, ``id``,
    ``revision``, ``date`` against the filename, ``day_boundary``, ``inputs``,
    ``written_at``, ``written_by`` — required whenever a descriptive field is
    carried). Staleness is not an integrity issue — it is
    computed on read — and a stored revision is not a journal or a digest.
    """
    check = CheckResult(name="digest_files", status="ok", count=0)
    files = _collect_digest_files()
    for path in files:
        check.count += 1
        rel_path = _rel_path(path)
        if digest_date_from_filename(path) is None:
            check.status = "warning"
            check.issues.append(
                f"{rel_path}: not a day digest filename (expected digest_YYYY-MM-DD.md)"
            )
            continue
        try:
            digest = read_digest_file(path)
        except DigestFileReadError:
            check.status = "warning"
            check.issues.append(f"{rel_path}: unreadable digest file")
            continue
        if not digest.problems:
            continue
        check.status = "warning"
        check.issues.append(f"{rel_path}: " + "; ".join(_digest_problem_text(digest.problems)))
    return asdict(check), len(files)


def _digest_problem_text(problems: Any) -> List[str]:
    """Deterministic one-line text for each digest problem kind."""
    text: List[str] = []
    for problem in problems:
        kind = str(problem.get("kind"))
        fields = problem.get("fields")
        if isinstance(fields, list) and fields:
            text.append(f"{kind} ({', '.join(str(field) for field in fields)})")
        else:
            text.append(kind)
    return text


def _related_entries_check() -> Dict[str, Any]:
    """The shared related_entries relation-target check (fragments + day digests).

    One issue per broken or invalid reference found by the shared audit
    (``tools.lib.relation_audit``), formatted deterministically as
    ``<source rel_path>: related_entries <reason> -> <target>``. An incomplete
    scan — a directory that could not be listed, a file that could not be
    read — is reported too, so a partial scan is never silently green. The
    check is read-only: a broken reference is reported, never repaired.
    """
    check = CheckResult(name="related_entries", status="ok", count=0)
    report = audit_related_entries(
        user_data_dir=get_user_data_dir(),
        journals_dir=get_journals_dir(),
    )
    for issue in report.issues:
        check.count += 1
        check.status = "warning"
        check.issues.append(
            f"{issue.source_path}: related_entries {issue.reason} -> {issue.target}"
        )
    for directory in report.unreadable_directories:
        check.count += 1
        check.status = "warning"
        check.issues.append(f"{directory}: unreadable directory during related_entries scan")
    for unreadable in report.unreadable_files:
        check.count += 1
        check.status = "warning"
        check.issues.append(f"{unreadable}: unreadable file during related_entries scan")
    return asdict(check)


def _document_check(name: str, spec: DocumentSpec) -> tuple[Dict[str, Any], int]:
    """The steward-file structural check (rules: ARCHITECTURE, *Steward stored form*).

    A missing ``alfred.md`` is the normal pre-first-write state and never an
    issue (decided). A present file is checked for structure only — source
    staleness is ``steward show``'s report, not an integrity defect, and a
    hand edit is the user's right: only a line the stored grammar cannot
    read (or unreadable bytes) is a warning here.
    """
    check = CheckResult(name=f"{name}_file", status="ok", count=0)
    try:
        file = read_steward_file(spec)
    except StewardFileReadError:
        check.status = "warning"
        check.count = 1
        check.issues.append(f"{spec.filename}: unreadable standing document")
        return asdict(check), 1
    if file is None:
        return asdict(check), 0
    check.count = 1
    if not file.problems:
        return asdict(check), 1
    check.status = "warning"
    for problem in file.problems:
        kind = str(problem.get("kind"))
        detail = str(problem.get("detail") or problem.get("field") or "")
        line = problem.get("line")
        suffix = f" (line {line})" if isinstance(line, int) and line > 1 else ""
        extra = f": {detail}" if detail else ""
        check.issues.append(f"{spec.filename}: {kind}{suffix}{extra}")
    return asdict(check), 1


def _load_fts_paths() -> set[str]:
    db_path = get_user_data_dir() / ".index" / "journals_fts.db"
    if not db_path.exists():
        return set()
    conn = sqlite3.connect(db_path)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT path FROM journals")
        return {str(row[0]).replace("\\", "/") for row in cursor.fetchall()}
    finally:
        conn.close()


def _attachment_candidates(raw_path: str, entry_file: Path) -> List[Path]:
    return attachment_reference_paths(
        raw_path, entry_dir=entry_file.parent, data_dir=get_user_data_dir()
    )


def _record_attachment_ref(check: CheckResult, raw_path: str, entry_file: Path) -> None:
    """Count one attachment reference and report it when no interpretation exists."""
    candidates = _attachment_candidates(raw_path, entry_file)
    if not candidates:
        return
    check.count += 1
    if not any(candidate.exists() for candidate in candidates):
        check.status = "warning"
        check.issues.append(f"{entry_file.name}: missing attachment {candidates[0].name}")


def _collect_topic_links() -> list[str]:
    if not get_by_topic_dir().exists():
        return []

    links: list[str] = []
    for index_file in get_by_topic_dir().glob("*.md"):
        content = index_file.read_text(encoding="utf-8")
        for match in TOPIC_LINK_PATTERN.finditer(content):
            links.append(match.group("path"))
    return links


def run_verify() -> Dict[str, Any]:
    """
    Run data integrity verification.

    Returns:
        {
            "success": bool,
            "total_journals": int,
            "checks": [CheckResult],
            "issues_count": int,
            "suggestion": str
        }
    """
    result: Dict[str, Any] = {
        "success": True,
        "total_journals": 0,
        "checks": [],
        "issues_count": 0,
        "suggestion": "",
    }

    journal_files = _collect_journal_files()
    journal_rel_paths = {_rel_path(file_path) for file_path in journal_files}

    result["total_journals"] = len(journal_files)

    # Check 1: Frontmatter validity
    frontmatter_check = CheckResult(name="frontmatter_valid", status="ok", count=0)

    for journal_file in journal_files:
        try:
            metadata = parse_journal_file(journal_file)
            if "_error" in metadata:
                frontmatter_check.status = "error"
                frontmatter_check.issues.append(f"{journal_file.name}: {metadata['_error']}")
            else:
                frontmatter_check.count += 1
                # Declared frontmatter kind must agree with the file name
                kind_issue = _frontmatter_kind_issue(metadata, journal_file)
                if kind_issue:
                    frontmatter_check.status = "warning"
                    frontmatter_check.issues.append(kind_issue)
                # Required fields come from the one per-kind rule
                for req_field in _required_fields_for(journal_file):
                    if req_field not in metadata or not metadata[req_field]:
                        frontmatter_check.status = "warning"
                        frontmatter_check.issues.append(f"{journal_file.name}: missing {req_field}")
                # A malformed notes region is an issue; a well-formed one is not
                notes_issue = _notes_region_issue(journal_file)
                if notes_issue:
                    frontmatter_check.status = "warning"
                    frontmatter_check.issues.append(notes_issue)
        except Exception as e:
            frontmatter_check.status = "error"
            frontmatter_check.issues.append(f"{journal_file.name}: {e}")

    result["checks"].append(asdict(frontmatter_check))

    # Check 1b: Required fields completeness (kept separate for six-check contract)
    required_check = CheckResult(name="required_fields", status="ok", count=0)
    for journal_file in journal_files:
        try:
            metadata = parse_journal_file(journal_file)
            if "_error" in metadata:
                continue
            required_check.count += 1
            for req_field in _required_fields_for(journal_file):
                if req_field not in metadata or not metadata[req_field]:
                    required_check.status = "warning"
                    required_check.issues.append(f"{journal_file.name}: missing {req_field}")
        except Exception:
            continue

    result["checks"].append(asdict(required_check))

    # Check 2: FTS index consistency
    fts_check = CheckResult(name="fts_consistency", status="ok", count=len(journal_files))
    fts_paths = _load_fts_paths()
    if not fts_paths and journal_rel_paths:
        fts_check.status = "warning"
        fts_check.issues.append(f"missing: {len(journal_rel_paths)} journals not indexed")
    else:
        missing_fts = sorted(journal_rel_paths - fts_paths)
        orphan_fts = sorted(fts_paths - journal_rel_paths)
        if missing_fts or orphan_fts:
            fts_check.status = "warning"
        for path in missing_fts:
            fts_check.issues.append(f"missing: {path}")
        for path in orphan_fts:
            fts_check.issues.append(f"orphan: {path}")

    result["checks"].append(asdict(fts_check))

    # Check 3: Attachment references in the body and in frontmatter attachments
    attachment_check = CheckResult(name="attachment_refs", status="ok", count=0)

    for journal_file in journal_files:
        try:
            metadata = parse_journal_file(journal_file)
            body = str(metadata.get("_body", ""))
            for raw_path in extract_body_attachment_refs(body):
                _record_attachment_ref(attachment_check, raw_path, journal_file)
            for attachment in normalize_attachment_entries(
                metadata.get("attachments"), mode="stored_metadata"
            ):
                raw_path = str(attachment.get("path") or "")
                if raw_path:
                    _record_attachment_ref(attachment_check, raw_path, journal_file)
        except Exception:
            pass

    result["checks"].append(asdict(attachment_check))

    # Check 4: by-topic index consistency
    topic_check = CheckResult(name="topic_consistency", status="ok", count=0)
    topic_links = _collect_topic_links()
    topic_check.count = len(topic_links)
    for rel_path in topic_links:
        if rel_path not in journal_rel_paths:
            topic_check.status = "warning"
            topic_check.issues.append(f"orphan: {rel_path}")

    result["checks"].append(asdict(topic_check))

    # Check 5: entry identity (live entry files only)
    result["checks"].append(_entry_id_check())

    # Check 6: day digests (stored form only; staleness is not an integrity issue)
    digest_check, total_digests = _digest_check()
    result["checks"].append(digest_check)
    result["total_digests"] = total_digests

    # Check 6b: related_entries relation targets of fragments and digests
    # (the shared source-aware audit; grouped right after the journal/digest
    # file checks it extends)
    result["checks"].append(_related_entries_check())

    # Check 7: the steward document (structure only; a hand edit is never an
    # issue, a missing file is the normal pre-first-write state)
    for name, spec in C8_DOCUMENTS.items():
        check, total = _document_check(name, spec)
        result["checks"].append(check)
        result[f"total_{name}_files"] = total

    # Count total issues
    total_issues = sum(len(c.get("issues", [])) for c in result["checks"])
    result["issues_count"] = total_issues

    # Set success
    result["success"] = total_issues == 0

    # Suggestion: one sentence per failing check naming what repairs it.
    failing_checks = [check for check in result["checks"] if check.get("status") != "ok"]
    if failing_checks:
        result["suggestion"] = " ".join(
            _CHECK_SUGGESTIONS.get(check["name"], _LOOK_SUGGESTION.format(name=check["name"]))
            for check in failing_checks
        )

    return result
