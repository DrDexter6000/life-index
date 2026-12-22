"""``steward show``: serve the steward file, as read-only as a reader can be.

No lock, no writes, no directories: a missing file is the normal pre-first-write
state and is reported with ``exists: false`` — nothing is created (this differs
from ``digest show`` on purpose: a missing digest for a known day is an
exception, a missing steward file is not).

The response serves the raw decoded text and the raw-byte sha256, the parsed
items with their per-item source states (``unchanged`` / ``changed`` / ``missing``
/ ``ambiguous``, computed against the live fragments now), the bare lines a hand
edit left, the stored revisions, and the file-level integrity fact
``written_bytes_verified``. A grammar-broken file is still served
(``structure_valid: false`` with the offending lines named); reading never
refuses and never repairs.

Cost contract: the fragment scan is skipped entirely when no item cites a
fragment (and when the file is missing), so a session-start ``show`` on an
empty or prose-only file opens no fragment file at all. When ids are cited,
the one pass of :func:`tools.steward.files.resolve_fragments` resolves them;
the metadata cache carries no id column, so no cheaper honest mechanism exists
(``sources_complete`` reports the pass honestly when it could not read
everything, and a missing answer is never reported as an empty one).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping

from .files import (
    FragmentResolution,
    StewardFile,
    StewardFileReadError,
    StoredStewardRevision,
    error_envelope,
    read_steward_file,
    read_steward_revisions,
    resolve_fragments,
    steward_path,
    success_envelope,
)
from ..lib.c8_documents import DocumentSpec, STEWARD
from ..lib.errors import ErrorCode


def _current_time() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _source_entry(item_source: Mapping[str, Any]) -> dict[str, Any]:
    """The response's ``source`` object of one parsed item source."""
    kind = str(item_source.get("kind"))
    if kind in ("fragment", "pending"):
        entry: dict[str, Any] = {
            "kind": "fragment" if kind == "fragment" else "pending_sha",
            "fragment_id": item_source.get("fragment_id"),
            "quote": item_source.get("quote"),
        }
        if kind == "fragment":
            entry["sha256"] = item_source.get("sha256")
        return entry
    if kind == "pointer":
        return {"kind": "pointer", "target_id": item_source.get("target_id")}
    return {"kind": kind}


def _fragment_state(
    item_id: str,
    item_line: int,
    fragment_id: str,
    stored_sha: str,
    resolution: FragmentResolution,
    problems: list[dict[str, Any]],
) -> dict[str, Any]:
    """The ``source_state`` / ``source_path`` report of one fragment-sourced item.

    An incomplete scan is reported as such and every fragment item's state is
    ``null`` with a problem entry: a missing answer is never reported as an
    empty one (the digest ``E0909`` honesty rule).
    """
    if not resolution.complete:
        problems.append(
            {
                "line": item_line,
                "kind": "source_scan_incomplete",
                "detail": item_id,
            }
        )
        return {"source_state": None, "source_path": None}
    hits = resolution.hits.get(fragment_id, [])
    if not hits:
        return {"source_state": "missing", "source_path": None}
    if len(hits) > 1:
        problems.append(
            {
                "line": item_line,
                "kind": "ambiguous_source",
                "detail": (
                    f"{item_id}: fragment {fragment_id} carried by"
                    f" {', '.join(hit.rel_path for hit in hits)}"
                ),
            }
        )
        return {"source_state": "ambiguous", "source_path": None}
    hit = hits[0]
    return {
        "source_state": "unchanged" if hit.sha256 == stored_sha else "changed",
        "source_path": hit.rel_path,
    }


# Problem kinds that are content defects rather than grammar breaks: every
# line still parses, so they never make a file "grammar-broken".
_ADVISORY_PROBLEM_KINDS = frozenset({"duplicate_id"})


def _grammar_ok(problems: list[dict[str, Any]]) -> bool:
    """``True`` when no grammar problem is present (advisory kinds ignored)."""
    return not [p for p in problems if p.get("kind") not in _ADVISORY_PROBLEM_KINDS]


def _item_entries(
    file: StewardFile, resolution: FragmentResolution | None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """``(items, extra_problems)`` of one parsed steward file."""
    items: list[dict[str, Any]] = []
    problems: list[dict[str, Any]] = []
    item_ids = file.body.item_ids()
    for item in file.body.items:
        source = item.source
        entry: dict[str, Any] = {
            "id": item.id,
            "section": item.section,
            "text": item.text,
            "line": item.line,
            "source": _source_entry(source),
            "source_state": None,
            "source_path": None,
        }
        if item.date is not None:
            entry["date"] = item.date
        kind = str(source.get("kind"))
        if kind in ("fragment", "pending") and resolution is not None:
            state = _fragment_state(
                item.id,
                item.line,
                str(source.get("fragment_id")),
                str(source.get("sha256", "-")),
                resolution,
                problems,
            )
            entry.update(state)
        elif kind == "pointer":
            entry["target_present"] = str(source.get("target_id")) in item_ids
        items.append(entry)
    return items, problems


def _revision_entries(spec: DocumentSpec) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """``(revisions, problems)`` of the stored revision files."""
    stored = read_steward_revisions(spec)
    entries: list[dict[str, Any]] = []
    problems: list[dict[str, Any]] = []
    by_revision: dict[int, list[StoredStewardRevision]] = {}
    for record in stored:
        by_revision.setdefault(record.revision, []).append(record)
    for revision in sorted(by_revision):
        group = by_revision[revision]
        duplicated = len(group) > 1
        if duplicated:
            rel_paths = sorted(f".revisions/{item.path.name}" for item in group)
            problems.append(
                {
                    "line": 1,
                    "kind": "duplicate_revision",
                    "revision": revision,
                    "detail": f"revision {revision} stored in: {', '.join(rel_paths)}",
                }
            )
        for record in group:
            entry: dict[str, Any] = {
                "revision": revision,
                "rel_path": f".revisions/{record.path.name}",
                "file_sha256": record.file_sha256,
                "problems": [dict(problem) for problem in record.problems],
            }
            if duplicated:
                entry["problems"].append(
                    {"line": 1, "kind": "duplicate_revision", "detail": str(revision)}
                )
            entries.append(entry)
    return entries, problems


def show_steward(view: str = "full", spec: DocumentSpec = STEWARD) -> dict[str, Any]:
    """``steward show``: serve the steward file (never a write)."""
    path = steward_path(spec)
    payload: dict[str, Any] = {
        "exists": False,
        "current_time": _current_time(),
        "rel_path": spec.filename,
        "path": str(path),
        "file_sha256": None,
        "text": None,
        "has_bom": False,
        "crlf": False,
        "line_count": None,
        "byte_count": 0,
        "revision": None,
        "written_at": None,
        "long": False,
        "long_reference": spec.long_reference,
        "written_bytes_verified": None,
        "structure_valid": True,
        "problems": [],
        "items": [],
        "items_total": 0,
        "bare_lines": [],
        "sources_complete": True,
        "unreadable_paths": [],
    }
    try:
        file = read_steward_file(spec)
    except StewardFileReadError as exc:
        return error_envelope(
            ErrorCode.WRITE_FAILED,
            "the standing document could not be read",
            {"path": spec.filename, "os_error": str(exc)},
            "Report the unreadable file to the user; do not retry automatically",
        )
    if file is not None:
        count = (
            len(file.body.items) + len(file.body.bare_lines)
            if spec.has_date_slot
            else file.line_count
        )
        payload.update(
            {
                "exists": True,
                "revision": file.revision,
                "written_at": file.written_at,
                "long": count is not None and count > spec.long_reference,
                "structure_valid": file.structure_valid,
                "problems": [*file.problems, *file.duplicate_ids],
                "items_total": len(file.body.items),
                "bare_lines": [
                    {"section": bare.section, "line": bare.line, "text": bare.text}
                    for bare in file.body.bare_lines
                ],
            }
        )
    if view == "session":
        session = {
            key: payload[key]
            for key in (
                "exists",
                "current_time",
                "rel_path",
                "path",
                "revision",
                "written_at",
                "items_total",
                "long",
                "long_reference",
                "structure_valid",
                "bare_lines",
            )
        }
        session["file_sha256"] = file.file_sha256 if file is not None else None
        session["problems"] = [{"line": p["line"], "kind": p["kind"]} for p in payload["problems"]]
        session["view"] = view
        session["items"] = [
            {
                "id": item.id,
                "section": item.section,
                "text": item.text,
                "source_kind": item.source["kind"],
                **(
                    {"target_id": item.source["target_id"]}
                    if item.source["kind"] == "pointer"
                    else {}
                ),
                **({"date": item.date} if spec.has_date_slot else {}),
            }
            for item in (file.body.items if file else ())
        ]
        if "persona" in spec.prose_sections:
            session["persona"] = "\n".join(file.body.persona_lines) if file else ""
        return success_envelope(session)
    if file is None:
        revisions, revision_problems = _revision_entries(spec)
        payload["revisions"] = revisions
        payload["problems"] = revision_problems
        payload["structure_valid"] = not revision_problems
        return success_envelope(payload)
    problems = list(file.problems)
    payload.update(
        {
            "file_sha256": file.file_sha256,
            "text": file.text,
            "has_bom": file.has_bom,
            "crlf": file.crlf,
            "line_count": file.line_count,
            "byte_count": len(file.raw),
            "written_bytes_verified": file.written_bytes_verified,
        }
    )
    resolution: FragmentResolution | None = None
    cited = {
        str(item.source.get("fragment_id"))
        for item in file.body.items
        if str(item.source.get("kind")) in ("fragment", "pending")
    }
    if cited:
        resolution = resolve_fragments(cited)
        payload["sources_complete"] = resolution.complete
        payload["unreadable_paths"] = list(resolution.unreadable_paths)

    items, item_problems = _item_entries(file, resolution)
    payload["items"] = items
    # A duplicated item id is a content defect, not a grammar break: every
    # line still parses, so it is listed here (with both line numbers) while
    # ``structure_valid`` stays true and a write that fixes the duplicate is
    # accepted.
    payload["problems"] = list(problems) + list(file.duplicate_ids) + item_problems
    payload["structure_valid"] = _grammar_ok(payload["problems"])

    revisions, revision_problems = _revision_entries(spec)
    payload["revisions"] = revisions
    payload["problems"] = list(payload["problems"]) + revision_problems
    payload["structure_valid"] = _grammar_ok(payload["problems"])
    return success_envelope(payload)


__all__ = ["show_steward"]
