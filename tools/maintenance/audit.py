"""Data Doctor maintenance audit envelope.

This module implements the m33 read-only audit surface. It intentionally keeps
detectors small and deterministic; repair and proposal validation live in later
steps.
"""

from __future__ import annotations

import os
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import yaml

from tools.lib.attachment import attachment_reference_paths, normalize_attachment_entries
from tools.lib.attachment_links import (
    ATTACHMENT_REF_PATTERN,
    MARKDOWN_INLINE_LINK_PATTERN,
    clean_markdown_link_target,
    is_external_link_target,
)
from tools.lib.c8_documents import C8_DOCUMENTS, is_document_revision
from tools.lib.fragment_notes import boundary_of, find_notes_region
from tools.lib.journal_files import (
    JournalFileKind,
    classify_journal_path,
    iter_journal_files,
    iter_journal_files_of_kind,
)
from tools.lib.schema import get_required_fields

AUDIT_SCHEMA_VERSION = "m33.maintenance_audit.v0"

AUDIT_DOMAINS: tuple[str, ...] = (
    "layout",
    "search_index",
    "frontmatter",
    "text_encoding",
    "links",
    "attachments",
    "revisions",
    "entity_nodes",
    "entity_relations",
    "import_jobs",
    "migration",
    "backup",
    "config",
    "path_portability",
    "privacy",
)

Issue = dict[str, Any]
Detector = Callable[[Path], list[Issue]]

_TIMESTAMPED_JOURNAL_COPY_RE = re.compile(
    r"^(life-index_\d{4}-\d{2}-\d{2}_\d+)_\d{8}_\d{6}_\d{6}(?:_\d+)?\.md$"
)
_ENTITY_GRAPH_BACKUP_RE = re.compile(r"^entity_graph\.yaml\.backup.*$")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _default_data_dir() -> Path:
    override = os.environ.get("LIFE_INDEX_DATA_DIR")
    if override:
        return Path(override)
    return Path.home() / "Documents" / "Life-Index"


def _rel_path(data_dir: Path, path: Path) -> str:
    try:
        return path.relative_to(data_dir).as_posix()
    except ValueError:
        return path.name


def _issue(
    *,
    domain: str,
    issue_type: str,
    evidence_path: str,
    message: str,
    evidence_kind: str = "issue",
    risk: str = "low",
    repair_class: str = "derived",
    repairable: bool = True,
) -> Issue:
    return {
        "issue_id": f"{domain}.{issue_type}:{evidence_path}",
        "domain": domain,
        "type": issue_type,
        "severity": "warning",
        "risk": risk,
        "repair_class": repair_class,
        "repairable": repairable,
        "message": message,
        "evidence": [{"path": evidence_path, "kind": evidence_kind}],
    }


def _detect_layout(data_dir: Path) -> list[Issue]:
    """Index B freshness is the layout contract (Phase 2B).

    The legacy ``INDEX.md`` / ``index_YYYY.md`` / ``index_YYYY-MM.md`` Markdown
    indexes are on-demand exports since Phase 2B and no longer part of the
    layout contract: the live navigation index is Index B
    (``.life-index/index-b/``), the same artifact ``health`` checks. This
    detector therefore runs the strict read-only Index B freshness check
    against this data dir (it never writes, never touches ``os.environ``) and
    emits at most one deterministic issue, so a healthy archive reports zero
    layout findings exactly like ``health`` does.

    An empty archive (no entries, no digests) also reports zero issues: there
    is nothing to navigate yet.
    """
    from tools.index_tree.materialize import (
        INDEX_B_DIR,
        INDEX_B_MANIFEST,
        build_freshness_payload,
    )

    payload = build_freshness_payload(data_dir=data_dir)
    entry_count = int(payload.get("entry_count") or 0)
    digest_count = int(payload.get("digest_count") or 0)
    if (entry_count == 0 and digest_count == 0) or payload.get("fresh") is True:
        return []

    stale_count = len(payload.get("stale_scopes") or []) + len(payload.get("removed_scopes") or [])
    manifest_missing = not (data_dir / INDEX_B_DIR / INDEX_B_MANIFEST).exists()
    message = (
        "Index B navigation index is missing; materialize it from the journals."
        if manifest_missing
        else f"Index B navigation index is stale ({stale_count} stale/removed scope(s))."
    )
    return [
        _issue(
            domain="layout",
            issue_type="stale_index_b",
            evidence_path=INDEX_B_DIR,
            evidence_kind="missing" if manifest_missing else "stale",
            message=message,
        )
    ]


def iter_live_markdown(data_dir: Path, unreadable: list[Path] | None = None) -> list[Path]:
    """Enumerate live Markdown content files, never dot-directories or indexes.

    Live content is fragments and digests under ``Journals/`` through the
    shared journal-file enumerator (which skips dot-directories such as
    ``.revisions/`` and never yields derived index files), registered root
    standing documents (``alfred.md``, ``user_profile.md``), and live entity
    profile pages under ``Entities/*.md`` when present.

    Dot-directories (``.revisions/``, ``.trash/``, ``.life-index/``,
    ``.index/``, ``.cache/``), the generated root index (``INDEX.md``),
    generated ``index_*.md`` files and ``by-topic/`` pages are not live
    content and are never scanned here.

    ``unreadable`` (when supplied) collects the journal paths that could not
    be listed.
    """
    paths: list[Path] = []
    paths.extend(
        iter_journal_files_of_kind(
            data_dir / "Journals",
            kinds=(JournalFileKind.FRAGMENT, JournalFileKind.DIGEST),
            unreadable=unreadable,
        )
    )
    for spec in C8_DOCUMENTS.values():
        standing_doc = data_dir / spec.filename
        if standing_doc.is_file():
            paths.append(standing_doc)
    entities_dir = data_dir / "Entities"
    if entities_dir.is_dir():
        paths.extend(sorted(p for p in entities_dir.glob("*.md") if p.is_file()))
    return paths


_iter_live_markdown = iter_live_markdown


def _iter_markdown(data_dir: Path) -> list[Path]:
    """Backwards-compatible alias for the live Markdown content files."""
    return _iter_live_markdown(data_dir)


def _read_utf8(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return None


def _parse_frontmatter(text: str) -> dict[str, Any] | None:
    if not text.startswith("---\n"):
        return None
    parts = text.split("---", 2)
    if len(parts) < 3:
        return None
    payload = yaml.safe_load(parts[1]) or {}
    return payload if isinstance(payload, dict) else None


def _text_without_notes(text: str) -> str:
    """The text with a journal's notes region removed, if it has one.

    Link and attachment scans see the original text only: note headers and
    note texts never produce link findings. The metadata comes from the
    shared reader (``frontmatter.parse_frontmatter``): this module's own
    substring ``---`` split cuts a legal field value containing ``---`` short
    and would then miss the boundary. The region is found by the one shared
    grammar rule (first line beginning with the marker prefix); the boundary
    value cannot occur in the original text, so the first occurrence is
    always the region.
    """
    from tools.lib.frontmatter import parse_frontmatter as _shared_parse

    metadata, _body = _shared_parse(text)
    boundary = boundary_of(metadata)
    if boundary is None:
        return text
    start = find_notes_region(text, boundary)
    if start is None:
        return text
    return text[:start]


def _body_start_offset(text: str) -> int:
    """Character offset where the Markdown body begins after readable frontmatter.

    Body link and bare-attachment scans must not re-parse a readable YAML
    frontmatter block that ``_collect_frontmatter_attachment_refs`` has already
    parsed — otherwise a frontmatter attachment path containing spaces (e.g.
    ``shared photo.txt``) gets truncated at the first space by the bare-body
    pattern into a phantom missing attachment. Files without a frontmatter
    block, with unreadable frontmatter, or with legacy frontmatter-embedded
    ``content:`` fall back to offset 0 so references in damaged or legacy text
    are never missed.
    """
    from tools.lib.frontmatter import (
        frontmatter_is_unreadable,
        frontmatter_opens_block,
        has_physical_content_key,
        is_frontmatter_delimiter_line,
    )

    if (
        not frontmatter_opens_block(text)
        or frontmatter_is_unreadable(text)
        or has_physical_content_key(text)
    ):
        return 0
    lines = text.splitlines(keepends=True)
    offset = len(lines[0])
    for line in lines[1:]:
        offset += len(line)
        if is_frontmatter_delimiter_line(line.rstrip("\r\n")):
            return offset
    return 0


def _detect_search_index(data_dir: Path) -> list[Issue]:
    index_dir = data_dir / ".index"
    if index_dir.exists():
        return []
    return [
        _issue(
            domain="search_index",
            issue_type="missing_rebuildable_index",
            evidence_path=".index",
            evidence_kind="missing",
            message="Search index directory is missing and can be rebuilt.",
        )
    ]


def _detect_frontmatter(data_dir: Path) -> list[Issue]:
    issues: list[Issue] = []
    for path in iter_journal_files(data_dir / "Journals"):
        text = _read_utf8(path)
        if text is None:
            continue
        rel = _rel_path(data_dir, path)
        try:
            metadata = _parse_frontmatter(text)
        except (yaml.YAMLError, ValueError):
            # PyYAML raises a plain ValueError (not a YAMLError) for an
            # impossible timestamp such as ``date: 2026-02-30``: that file is
            # one finding, and the domain keeps auditing the other files.
            issues.append(
                _issue(
                    domain="frontmatter",
                    issue_type="invalid_yaml",
                    evidence_path=rel,
                    evidence_kind="invalid",
                    message="Journal frontmatter is not valid YAML.",
                    risk="medium",
                    repair_class="proposal",
                    repairable=False,
                )
            )
            continue
        if metadata is None:
            issues.append(
                _issue(
                    domain="frontmatter",
                    issue_type="missing_frontmatter",
                    evidence_path=rel,
                    evidence_kind="missing",
                    message="Journal frontmatter block is missing or malformed.",
                    risk="medium",
                    repair_class="proposal",
                    repairable=False,
                )
            )
            continue
        # Required fields come from the one per-kind rule (schema SSOT); the
        # file name decides the kind. iter_journal_files yields fragments
        # only, whose rule is defined.
        for field in get_required_fields(classify_journal_path(path)):
            if field not in metadata:
                issues.append(
                    _issue(
                        domain="frontmatter",
                        issue_type=f"missing_{field}",
                        evidence_path=rel,
                        evidence_kind="missing",
                        message=f"Journal frontmatter is missing required field {field}.",
                        risk="medium",
                        repair_class="proposal",
                        repairable=False,
                    )
                )
    return issues


def _detect_text_encoding(data_dir: Path) -> list[Issue]:
    issues: list[Issue] = []
    for path in _iter_live_markdown(data_dir):
        rel = _rel_path(data_dir, path)
        raw = path.read_bytes()
        if raw.startswith(b"\xef\xbb\xbf"):
            issues.append(
                _issue(
                    domain="text_encoding",
                    issue_type="utf8_bom",
                    evidence_path=rel,
                    evidence_kind="encoding",
                    message="Markdown file starts with a UTF-8 BOM.",
                    risk="medium",
                    repair_class="proposal",
                    repairable=False,
                )
            )
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            issues.append(
                _issue(
                    domain="text_encoding",
                    issue_type="invalid_utf8",
                    evidence_path=rel,
                    evidence_kind="encoding",
                    message="Markdown file is not valid UTF-8.",
                    risk="high",
                    repair_class="proposal",
                    repairable=False,
                )
            )
            continue
        if "\ufffd" in text or "Ã" in text:
            issues.append(
                _issue(
                    domain="text_encoding",
                    issue_type="mojibake_indicator",
                    evidence_path=rel,
                    evidence_kind="encoding",
                    message="Markdown file contains mojibake indicators.",
                    risk="medium",
                    repair_class="proposal",
                    repairable=False,
                )
            )
    return issues


# Markdown link targets come from the one shared inline-link grammar
# (``tools.lib.attachment_links``) so the ``links`` and ``attachments``
# detectors read exactly the same targets ``verify`` reads — a ``#`` or a
# balanced ``(1)`` inside a local file name is never truncated into a
# false missing/orphan finding.
def _is_external_link(target: str) -> bool:
    return is_external_link_target(target)


def _link_target_exists(path: Path, raw_target: str, data_dir: Path) -> bool | None:
    """Whether a Markdown link target exists under the page dir or the data root.

    Entry bodies write links relative to the entry file; generated
    ``by-topic/*.md`` pages write them relative to the data root. Both bases
    are accepted. ``None`` means no candidate stays inside the data directory,
    so there is no resolved target to judge and the link is not a finding.
    """
    root = data_dir.resolve()
    checked = False
    for base in (path.parent, data_dir):
        target_path = (base / raw_target).resolve()
        try:
            target_path.relative_to(root)
        except ValueError:
            continue
        checked = True
        if target_path.exists():
            return True
    return False if checked else None


def _detect_links(data_dir: Path) -> list[Issue]:
    issues: list[Issue] = []
    for path in _iter_live_markdown(data_dir):
        text = _read_utf8(path)
        if text is None:
            continue
        text = _text_without_notes(text)
        body_start = _body_start_offset(text)
        body_slice = text[body_start:]
        rel = _rel_path(data_dir, path)
        broken_lines: dict[str, list[int]] = {}
        target_order: list[str] = []
        for match in MARKDOWN_INLINE_LINK_PATTERN.finditer(body_slice):
            raw_target = clean_markdown_link_target(match.group("target"))
            if (
                not raw_target
                or _is_external_link(raw_target)
                or _link_points_into_attachments(path, raw_target, data_dir)
            ):
                continue
            if _link_target_exists(path, raw_target, data_dir) is False:
                line = text.count("\n", 0, body_start + match.start()) + 1
                if raw_target not in broken_lines:
                    broken_lines[raw_target] = []
                    target_order.append(raw_target)
                if line not in broken_lines[raw_target]:
                    broken_lines[raw_target].append(line)
        for target in target_order:
            lines = broken_lines[target]
            issue = _issue(
                domain="links",
                issue_type="missing_markdown_target",
                evidence_path=rel,
                evidence_kind="broken_link",
                message="Markdown link target is missing.",
                risk="medium",
                repair_class="plan",
                repairable=False,
            )
            if len(target_order) > 1:
                # One issue per broken (source file, target); keep the old
                # file-scoped id when the file has a single broken target.
                issue["issue_id"] = f"links.missing_markdown_target:{rel}:{target}"
            issue["evidence"][0]["target"] = target
            issue["evidence"][0]["line"] = lines[0]
            if len(lines) > 1:
                issue["evidence"][0]["lines"] = lines
            issues.append(issue)
    return issues


_DATED_ATTACHMENT_REF_RE = re.compile(r"^attachments/\d{4}/\d{2}/")


def _canonical_missing_attachment(
    candidates: list[tuple[Path, str]],
) -> tuple[Path, str] | None:
    """The single canonical attachments/ candidate used when none exists."""
    under_attachments = [
        (resolved, rel) for resolved, rel in candidates if rel.startswith("attachments/")
    ]
    if not under_attachments:
        return None
    for candidate in under_attachments:
        if _DATED_ATTACHMENT_REF_RE.match(candidate[1]):
            return candidate
    return under_attachments[0]


def _add_attachment_refs(
    refs: dict[str, list[dict[str, Any]]],
    raw_path: str,
    *,
    entry_dir: Path,
    data_dir: Path,
    source_path: str = "",
    location: str = "body",
    line: int | None = None,
) -> None:
    """Register the data-relative file(s) one attachment reference resolves to.

    Resolution is the one shared rule
    (:func:`tools.lib.attachment.attachment_reference_paths`): a reference is
    present when any of its candidate paths exists, and only the existing
    candidates count as references then (so a reference beside the entry file
    and a data-root-relative one both mark the real file referenced). When no
    candidate exists, only the single most canonical candidate under
    ``attachments/`` is registered (preferring the dated
    ``attachments/YYYY/MM/...`` form) so one missing reference yields one
    missing-attachment finding.

    Every registered ref keeps its source provenance (which journal referenced
    it, frontmatter or body, and the body line).
    """
    root = data_dir.resolve()
    candidates: list[tuple[Path, str]] = []
    seen_rels: set[str] = set()
    for candidate in attachment_reference_paths(raw_path, entry_dir=entry_dir, data_dir=data_dir):
        resolved = candidate.resolve()
        try:
            rel = resolved.relative_to(root).as_posix()
        except ValueError:
            continue
        if rel in seen_rels:
            continue
        seen_rels.add(rel)
        candidates.append((resolved, rel))
    if not candidates:
        return
    present = [(resolved, rel) for resolved, rel in candidates if resolved.exists()]
    if present:
        selected = present
    else:
        canonical = _canonical_missing_attachment(candidates)
        if canonical is None:
            return
        selected = [canonical]
    provenance = {
        "source_path": source_path,
        "location": location,
        "line": line,
        "raw_ref": raw_path,
    }
    for _resolved, rel in selected:
        refs.setdefault(rel, []).append(provenance)


def _collect_frontmatter_attachment_refs(
    path: Path,
    text: str,
    data_dir: Path,
    refs: dict[str, list[dict[str, Any]]],
    *,
    entry_dir: Path | None = None,
    source_path: str | None = None,
) -> None:
    """Add every frontmatter ``attachments`` entry to the data-relative refs.

    The stored ``rel_path`` is written relative to the entry file (``write``
    stores ``../../../attachments/...``); it is resolved with the same shared
    rule as every body image link.
    """
    from tools.lib.frontmatter import parse_frontmatter

    metadata, _body = parse_frontmatter(text)
    entries = normalize_attachment_entries(metadata.get("attachments"), mode="stored_metadata")
    effective_entry_dir = entry_dir if entry_dir is not None else path.parent
    effective_source_path = source_path if source_path is not None else _rel_path(data_dir, path)
    for entry in entries:
        _add_attachment_refs(
            refs,
            str(entry.get("path") or ""),
            entry_dir=effective_entry_dir,
            data_dir=data_dir,
            source_path=effective_source_path,
            location="frontmatter",
            line=None,
        )


def _link_points_into_attachments(
    path: Path,
    raw_target: str,
    data_dir: Path,
    *,
    entry_dir: Path | None = None,
) -> bool:
    """Whether a non-image Markdown link resolves into the attachments tree.

    The entry-relative and data-root-relative interpretations must stay under
    ``attachments/``; the attachments-root fallback in
    :func:`attachment_reference_paths` is for image and frontmatter
    references, and would otherwise read every ordinary Markdown link as a
    bare attachment name. A bare legacy filename whose archive candidate
    actually exists counts as an attachment link too.
    """
    effective_entry_dir = entry_dir if entry_dir is not None else path.parent
    attachments_root = (data_dir / "attachments").resolve()
    for base in (effective_entry_dir, data_dir):
        try:
            (base / raw_target).resolve().relative_to(attachments_root)
        except ValueError:
            continue
        return True
    root = data_dir.resolve()
    for candidate in attachment_reference_paths(
        raw_target, entry_dir=effective_entry_dir, data_dir=data_dir
    ):
        resolved = candidate.resolve()
        try:
            rel = resolved.relative_to(root)
        except ValueError:
            continue
        if rel.parts and rel.parts[0] == "attachments" and resolved.exists():
            return True
    return False


def collect_markdown_attachment_refs(
    path: Path,
    text: str,
    data_dir: Path,
    refs: dict[str, list[dict[str, Any]]],
    *,
    entry_dir: Path | None = None,
    source_path: str | None = None,
) -> None:
    """Collect frontmatter and body attachment references from one Markdown file."""
    effective_entry_dir = entry_dir if entry_dir is not None else path.parent
    effective_source_path = source_path if source_path is not None else _rel_path(data_dir, path)
    _collect_frontmatter_attachment_refs(
        path,
        text,
        data_dir,
        refs,
        entry_dir=effective_entry_dir,
        source_path=effective_source_path,
    )
    body_text = _text_without_notes(text)
    body_start = _body_start_offset(body_text)
    body_slice = body_text[body_start:]
    for match in MARKDOWN_INLINE_LINK_PATTERN.finditer(body_slice):
        full = match.group(0)
        target = clean_markdown_link_target(match.group("target"))
        if not target or _is_external_link(target):
            continue
        if not full.startswith("!") and not _link_points_into_attachments(
            path, target, data_dir, entry_dir=effective_entry_dir
        ):
            continue
        line = body_text.count("\n", 0, body_start + match.start()) + 1
        _add_attachment_refs(
            refs,
            target,
            entry_dir=effective_entry_dir,
            data_dir=data_dir,
            source_path=effective_source_path,
            location="body",
            line=line,
        )
    # Bare body references (``(../)*attachments/...`` outside any Markdown
    # link) come from the one shared extractor, exactly as ``verify`` reads
    # them. Markdown image/attachment links were consumed above; the ``plain``
    # group here only adds references those matches did not cover.
    for match in ATTACHMENT_REF_PATTERN.finditer(body_slice):
        plain_ref = match.group("plain") or ""
        if not plain_ref:
            continue
        line = body_text.count("\n", 0, body_start + match.start()) + 1
        _add_attachment_refs(
            refs,
            plain_ref,
            entry_dir=effective_entry_dir,
            data_dir=data_dir,
            source_path=effective_source_path,
            location="body",
            line=line,
        )


_collect_markdown_attachment_refs = collect_markdown_attachment_refs


def _iter_revision_markdown(data_dir: Path) -> list[Path]:
    """Historical Markdown snapshots under every ``.revisions/`` directory.

    Both journal-local ``Journals/**/.revisions/`` snapshots and the data-root
    ``.revisions/`` history are scanned by explicit directory traversal (never
    by a catch-all ``*.md`` glob). Dot-prefixed staging temps are skipped.
    """
    candidates: set[Path] = set()
    revisions_roots: list[Path] = []
    data_revisions = data_dir / ".revisions"
    if data_revisions.is_dir():
        revisions_roots.append(data_revisions)
    journals_root = data_dir / "Journals"
    if journals_root.is_dir():
        for candidate_dir in sorted(journals_root.rglob(".revisions")):
            if candidate_dir.is_dir():
                revisions_roots.append(candidate_dir)
    for revisions_root in revisions_roots:
        for path in sorted(revisions_root.rglob("*")):
            if path.is_file() and path.name.endswith(".md") and not path.name.startswith("."):
                candidates.add(path)
    return sorted(candidates, key=lambda item: _rel_path(data_dir, item))


def _revision_entry_dir(data_dir: Path, revision_path: Path) -> Path:
    """The original entry directory a historical snapshot's paths are relative to.

    A snapshot under ``Journals/YYYY/MM/.revisions/`` was copied from
    ``Journals/YYYY/MM/`` and a snapshot under the data-root ``.revisions/``
    from the data root, so references resolve against the directory holding
    the ``.revisions/`` container.
    """
    try:
        relative_parts = revision_path.relative_to(data_dir).parts
    except ValueError:
        return revision_path.parent
    for index, part in enumerate(relative_parts):
        if part == ".revisions":
            if index == 0:
                return data_dir
            return data_dir.joinpath(*relative_parts[:index])
    return revision_path.parent


def _historical_revision_attachment_refs(data_dir: Path) -> dict[str, list[str]]:
    """Map data-relative attachment paths to the ``.revisions/`` snapshots referencing them.

    Read-only: scans historical Markdown snapshots under journal-local
    ``.revisions/`` directories and the data-root ``.revisions/`` directory
    for frontmatter attachment entries and body image/attachment links, using
    the same shared resolution rule as live Markdown.
    """
    revision_refs: dict[str, list[str]] = {}
    for revision_path in _iter_revision_markdown(data_dir):
        text = _read_utf8(revision_path)
        if text is None:
            continue
        source_path = _rel_path(data_dir, revision_path)
        per_file: dict[str, list[dict[str, Any]]] = {}
        _collect_markdown_attachment_refs(
            revision_path,
            text,
            data_dir,
            per_file,
            entry_dir=_revision_entry_dir(data_dir, revision_path),
            source_path=source_path,
        )
        for attachment_rel in per_file:
            refs = revision_refs.setdefault(attachment_rel, [])
            if source_path not in refs:
                refs.append(source_path)
    return {attachment: sorted(refs) for attachment, refs in sorted(revision_refs.items())}


def _attachment_refs(data_dir: Path) -> dict[str, list[dict[str, Any]]]:
    refs: dict[str, list[dict[str, Any]]] = {}
    for path in _iter_live_markdown(data_dir):
        text = _read_utf8(path)
        if text is None:
            continue
        _collect_markdown_attachment_refs(path, text, data_dir, refs)
    return refs


def _attachment_source_evidence(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicated source-reference evidence for one missing attachment."""
    evidence: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for entry in entries:
        item = {
            "path": entry.get("source_path", ""),
            "kind": "source_reference",
            "location": entry.get("location"),
            "line": entry.get("line"),
            "raw_ref": entry.get("raw_ref"),
        }
        key = (item["path"], item["location"], item["line"], item["raw_ref"])
        if key in seen:
            continue
        seen.add(key)
        evidence.append(item)
    return evidence


def _detect_attachments(data_dir: Path) -> list[Issue]:
    issues: list[Issue] = []
    refs = _attachment_refs(data_dir)
    for ref in sorted(refs):
        if ref.startswith("attachments/") and not (data_dir / ref).exists():
            issue = _issue(
                domain="attachments",
                issue_type="missing_attachment",
                evidence_path=ref,
                evidence_kind="missing",
                message="Referenced attachment is missing.",
                risk="medium",
                repair_class="review",
                repairable=False,
            )
            issue["evidence"].extend(_attachment_source_evidence(refs.get(ref, [])))
            issues.append(issue)
    attachments_root = data_dir / "attachments"
    if attachments_root.exists():
        historical_refs = _historical_revision_attachment_refs(data_dir)
        for path in sorted(p for p in attachments_root.rglob("*") if p.is_file()):
            rel = _rel_path(data_dir, path)
            if rel not in refs:
                issue = _issue(
                    domain="attachments",
                    issue_type="orphan_attachment_candidate",
                    evidence_path=rel,
                    evidence_kind="orphan_candidate",
                    message="Attachment is not referenced by Markdown fixtures.",
                    risk="medium",
                    repair_class="archive",
                    repairable=True,
                )
                for revision_rel in historical_refs.get(rel, []):
                    issue["evidence"].append(
                        {"path": revision_rel, "kind": "historical_revision_reference"}
                    )
                issues.append(issue)
    return issues


def _detect_revisions(data_dir: Path) -> list[Issue]:
    issues: list[Issue] = []
    journals_root = data_dir / "Journals"
    if journals_root.exists():
        for path in sorted(p for p in journals_root.rglob("life-index_*.md") if p.is_file()):
            if ".revisions" in path.parts:
                continue
            match = _TIMESTAMPED_JOURNAL_COPY_RE.match(path.name)
            if not match:
                continue

            canonical = path.with_name(f"{match.group(1)}.md")
            rel = _rel_path(data_dir, path)
            canonical_rel = _rel_path(data_dir, canonical)
            repairable = canonical.exists() and canonical.is_file()
            issues.append(
                {
                    "issue_id": f"revisions.loose_timestamped_journal_copy:{rel}",
                    "domain": "revisions",
                    "type": "loose_timestamped_journal_copy",
                    "severity": "warning",
                    "risk": "low" if repairable else "medium",
                    "repair_class": "archive" if repairable else "review",
                    "repairable": repairable,
                    "message": (
                        "Timestamped journal copy is loose in Journals; archive it "
                        "outside the canonical journal tree."
                        if repairable
                        else (
                            "Timestamped journal copy is loose in Journals but no "
                            "canonical original exists."
                        )
                    ),
                    "evidence": [
                        {"path": rel, "kind": "duplicate"},
                        {"path": canonical_rel, "kind": "canonical"},
                    ],
                }
            )

    primary_graph = data_dir / "entity_graph.yaml"
    for path in sorted(p for p in data_dir.glob("entity_graph.yaml.backup*") if p.is_file()):
        if not _ENTITY_GRAPH_BACKUP_RE.match(path.name):
            continue
        rel = _rel_path(data_dir, path)
        primary_rel = _rel_path(data_dir, primary_graph)
        repairable = primary_graph.exists() and primary_graph.is_file()
        issues.append(
            {
                "issue_id": f"revisions.entity_graph_backup_copy:{rel}",
                "domain": "revisions",
                "type": "entity_graph_backup_copy",
                "severity": "warning",
                "risk": "low" if repairable else "medium",
                "repair_class": "archive" if repairable else "review",
                "repairable": repairable,
                "message": (
                    "Entity graph backup copy is loose in the data root; archive it "
                    "outside the active graph path."
                    if repairable
                    else (
                        "Entity graph backup copy is loose in the data root but no "
                        "canonical entity_graph.yaml exists."
                    )
                ),
                "evidence": [
                    {"path": rel, "kind": "backup_copy"},
                    {"path": primary_rel, "kind": "canonical"},
                ],
            }
        )

    # A standing-document write stages its bytes at the data root; a leftover
    # temp matching any registered C8 temp_prefix is a crash orphan.
    temp_prefixes = tuple(spec.temp_prefix for spec in C8_DOCUMENTS.values())
    try:
        root_entries = sorted(data_dir.iterdir())
    except OSError:
        root_entries = []
    for path in root_entries:
        if path.is_file() and path.name.endswith(".tmp") and path.name.startswith(temp_prefixes):
            issues.append(
                _issue(
                    domain="revisions",
                    issue_type="loose_revision_candidate",
                    evidence_path=_rel_path(data_dir, path),
                    evidence_kind="orphan_candidate",
                    message=(
                        "Standing document staging temp left by an interrupted write;"
                        " review before deleting."
                    ),
                    risk="medium",
                    repair_class="review",
                    repairable=False,
                )
            )
    revisions_root = data_dir / ".revisions"
    if not revisions_root.exists():
        return issues
    # Stored steward revisions (alfred.rev<N>.md and the sha-suffixed
    # collision form) are canonical: the steward file's previous versions are
    # published there create-only, so they are not loose junk and stay out of
    # this advisory detector — matched through the one shared pattern.
    # Crash-orphaned staging temps (.steward-*.tmp) keep being reported.

    issues.extend(
        [
            _issue(
                domain="revisions",
                issue_type="loose_revision_candidate",
                evidence_path=_rel_path(data_dir, path),
                evidence_kind="orphan_candidate",
                message="Revision sidecar needs review before any pruning.",
                risk="medium",
                repair_class="review",
                repairable=False,
            )
            for path in sorted(p for p in revisions_root.rglob("*") if p.is_file())
            if path.parent != revisions_root or not is_document_revision(path.name)
        ]
    )

    return issues


def _load_entity_payload(data_dir: Path) -> dict[str, Any]:
    graph_path = data_dir / "entity_graph.yaml"
    if not graph_path.exists():
        return {"entities": []}
    payload = yaml.safe_load(graph_path.read_text(encoding="utf-8")) or {"entities": []}
    if not isinstance(payload, dict):
        raise ValueError("entity_graph.yaml must contain a mapping")
    entities = payload.get("entities", [])
    if not isinstance(entities, list):
        raise ValueError("entities must be a list")
    return payload


def _entity_label_values(entity: dict[str, Any]) -> list[str]:
    labels: list[str] = []
    primary = entity.get("primary_name")
    if isinstance(primary, str) and primary:
        labels.append(primary)
    aliases = entity.get("aliases", []) or []
    if isinstance(aliases, list):
        labels.extend(alias for alias in aliases if isinstance(alias, str) and alias)
    return labels


def _detect_entity_nodes(data_dir: Path) -> list[Issue]:
    payload = _load_entity_payload(data_dir)
    entities = payload.get("entities", []) or []
    seen: dict[str, str] = {}
    issues: list[Issue] = []
    for entity in entities:
        if not isinstance(entity, dict):
            continue
        entity_id = str(entity.get("id", "unknown"))
        for label in _entity_label_values(entity):
            key = label.casefold()
            if key in seen and seen[key] != entity_id:
                issues.append(
                    _issue(
                        domain="entity_nodes",
                        issue_type="duplicate_alias",
                        evidence_path="entity_graph.yaml",
                        evidence_kind="duplicate",
                        message="Entity alias or primary name resolves to multiple entities.",
                        risk="high",
                        repair_class="proposal",
                        repairable=False,
                    )
                )
            else:
                seen[key] = entity_id
    return issues


def _detect_entity_relations(data_dir: Path) -> list[Issue]:
    payload = _load_entity_payload(data_dir)
    entities = payload.get("entities", []) or []
    entity_ids = {str(entity.get("id")) for entity in entities if isinstance(entity, dict)}
    issues: list[Issue] = []
    for entity in entities:
        if not isinstance(entity, dict):
            continue
        for relationship in entity.get("relationships", []) or []:
            if not isinstance(relationship, dict):
                continue
            target = str(relationship.get("target", ""))
            if target and target not in entity_ids:
                issues.append(
                    _issue(
                        domain="entity_relations",
                        issue_type="dangling_relation_target",
                        evidence_path="entity_graph.yaml",
                        evidence_kind="dangling",
                        message="Entity relationship references a missing target.",
                        risk="high",
                        repair_class="proposal",
                        repairable=False,
                    )
                )
    return issues


def _detect_import_jobs(data_dir: Path) -> list[Issue]:
    issues: list[Issue] = []
    imports_root = data_dir / ".life-index" / "imports"
    if not imports_root.exists():
        return issues
    for ledger in sorted(imports_root.rglob("ledger.json")):
        rel = _rel_path(data_dir, ledger)
        try:
            payload = json.loads(ledger.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            issues.append(
                _issue(
                    domain="import_jobs",
                    issue_type="invalid_ledger_json",
                    evidence_path=rel,
                    evidence_kind="invalid",
                    message="Import job ledger is not valid JSON.",
                    risk="medium",
                    repair_class="plan",
                    repairable=False,
                )
            )
            continue
        if payload.get("status") not in {"completed", "rolled_back"}:
            issues.append(
                _issue(
                    domain="import_jobs",
                    issue_type="unfinished_import_job",
                    evidence_path=rel,
                    evidence_kind="state",
                    message="Import job is not in a terminal state.",
                    risk="medium",
                    repair_class="plan",
                    repairable=False,
                )
            )
        manifest_rel = payload.get("rollback_manifest_rel_path")
        if (
            isinstance(manifest_rel, str)
            and manifest_rel
            and not (data_dir / manifest_rel).exists()
        ):
            issues.append(
                _issue(
                    domain="import_jobs",
                    issue_type="missing_rollback_manifest",
                    evidence_path=rel,
                    evidence_kind="missing",
                    message="Import job references a missing rollback manifest.",
                    risk="high",
                    repair_class="plan",
                    repairable=False,
                )
            )
    return issues


def _detect_migration(data_dir: Path) -> list[Issue]:
    marker = data_dir / ".life-index" / "migration_required.marker"
    if not marker.exists():
        return []
    return [
        _issue(
            domain="migration",
            issue_type="migration_dry_run_required",
            evidence_path=_rel_path(data_dir, marker),
            evidence_kind="state",
            message="Migration marker indicates migrate --dry-run should be reviewed.",
            risk="medium",
            repair_class="plan",
            repairable=False,
        )
    ]


def _detect_backup(data_dir: Path) -> list[Issue]:
    manifest = data_dir / ".life-index" / "backup_manifest.json"
    if manifest.exists():
        return []
    return [
        _issue(
            domain="backup",
            issue_type="backup_manifest_missing",
            evidence_path=".life-index/backup_manifest.json",
            evidence_kind="missing",
            message="Backup readiness manifest is missing.",
            risk="medium",
            repair_class="diagnostic",
            repairable=False,
        )
    ]


_SECRET_KEY_RE = re.compile(r"(api[_-]?key|token|secret|password)", re.IGNORECASE)


def _detect_config(data_dir: Path) -> list[Issue]:
    issues: list[Issue] = []
    config_root = data_dir / ".life-index"
    for path in sorted(config_root.glob("config.*")) if config_root.exists() else []:
        text = _read_utf8(path)
        if text is None:
            continue
        if _SECRET_KEY_RE.search(text):
            issues.append(
                _issue(
                    domain="config",
                    issue_type="secret_key_present_redacted",
                    evidence_path=_rel_path(data_dir, path),
                    evidence_kind="redacted",
                    message="Config contains secret-like key names; values are redacted.",
                    risk="high",
                    repair_class="review",
                    repairable=False,
                )
            )
    return issues


_ABSOLUTE_PATH_RE = re.compile(r"([A-Za-z]:\\[^\s]+|/home/[^\s]+|/Users/[^\s]+|/mnt/[a-z]/[^\s]+)")


def _detect_path_portability(data_dir: Path) -> list[Issue]:
    issues: list[Issue] = []
    for path in _iter_live_markdown(data_dir):
        text = _read_utf8(path)
        if text is None:
            continue
        if _ABSOLUTE_PATH_RE.search(text):
            issues.append(
                _issue(
                    domain="path_portability",
                    issue_type="absolute_path_reference",
                    evidence_path=_rel_path(data_dir, path),
                    evidence_kind="portability",
                    message="Markdown contains an absolute local path reference.",
                    risk="medium",
                    repair_class="proposal",
                    repairable=False,
                )
            )
    return issues


_TOKEN_RE = re.compile(r"(ghp_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{16,})")


def _detect_privacy(data_dir: Path) -> list[Issue]:
    issues: list[Issue] = []
    for path in _iter_live_markdown(data_dir):
        text = _read_utf8(path)
        if text is None:
            continue
        if _TOKEN_RE.search(text):
            issues.append(
                _issue(
                    domain="privacy",
                    issue_type="secret_like_token_redacted",
                    evidence_path=_rel_path(data_dir, path),
                    evidence_kind="redacted",
                    message="Markdown contains a secret-like token pattern; value is redacted.",
                    risk="high",
                    repair_class="review",
                    repairable=False,
                )
            )
    return issues


def _empty_detector(data_dir: Path) -> list[Issue]:
    _ = data_dir
    return []


DETECTORS: dict[str, Detector] = {
    "layout": _detect_layout,
    "search_index": _detect_search_index,
    "frontmatter": _detect_frontmatter,
    "text_encoding": _detect_text_encoding,
    "links": _detect_links,
    "attachments": _detect_attachments,
    "revisions": _detect_revisions,
    "entity_nodes": _detect_entity_nodes,
    "entity_relations": _detect_entity_relations,
    "import_jobs": _detect_import_jobs,
    "migration": _detect_migration,
    "backup": _detect_backup,
    "config": _detect_config,
    "path_portability": _detect_path_portability,
    "privacy": _detect_privacy,
}


def parse_domains(raw_domains: str | None) -> list[str]:
    if not raw_domains:
        return list(AUDIT_DOMAINS)
    domains = [part.strip() for part in raw_domains.split(",") if part.strip()]
    unknown = sorted(set(domains) - set(AUDIT_DOMAINS))
    if unknown:
        raise ValueError(f"Unknown maintenance audit domain(s): {', '.join(unknown)}")
    return domains


def run_audit(
    data_dir: str | Path | None = None, domains: list[str] | None = None
) -> dict[str, Any]:
    root = Path(data_dir) if data_dir is not None else _default_data_dir()
    selected_domains = domains or list(AUDIT_DOMAINS)

    issues: list[Issue] = []
    detector_rows: list[dict[str, Any]] = []
    detector_status: dict[str, str] = {}
    domain_counts: dict[str, int] = {}

    for domain in selected_domains:
        detector = DETECTORS[domain]
        status = "ok"
        domain_issues: list[Issue] = []
        error: str | None = None
        try:
            domain_issues = detector(root)
        except Exception as exc:  # pragma: no cover - defensive envelope guard
            status = "error"
            error = exc.__class__.__name__

        issues.extend(domain_issues)
        detector_status[domain] = status
        domain_counts[domain] = len(domain_issues)

        row: dict[str, Any] = {
            "domain": domain,
            "status": status,
            "issue_count": len(domain_issues),
        }
        if error is not None:
            row["error"] = error
        detector_rows.append(row)

    total_issues = len(issues)
    return {
        "success": True,
        "schema_version": AUDIT_SCHEMA_VERSION,
        "command": "maintenance audit",
        "generated_at": _now_iso(),
        "summary": {
            "total_issues": total_issues,
            "domain_counts": domain_counts,
            "detector_status": detector_status,
            "truncated": False,
            "limit": None,
            "offset": 0,
            "has_more": False,
        },
        "detectors": detector_rows,
        "issues": issues,
        "error": None,
    }


__all__ = ["AUDIT_DOMAINS", "AUDIT_SCHEMA_VERSION", "parse_domains", "run_audit"]
