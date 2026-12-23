"""``digest list``: a paginated, strictly read-only listing of current day digests.

No lock, no writes, no directories, no SQLite. Which files count as a day
digest is the one shared admission rule
(:func:`tools.digest.admission.scan_digest_admission`), read straight from
``Journals/``: CHARTER §1.10 C3 keeps digests out of FTS, the metadata cache
and search, so there is no index to consult.

Filtering and ``total`` come first, the ``offset`` / ``limit`` window after.
The ``scan`` block describes the whole archive walk, not only the date range.
"""

from __future__ import annotations

import re
from typing import Any

from ..lib.errors import ErrorCode
from .admission import AdmittedDigest, scan_digest_admission
from .files import InvalidDigestInput, error_envelope, parse_calendar_day, success_envelope

DIGEST_LIST_DEFAULT_LIMIT = 20
DIGEST_LIST_LIMIT_MIN = 1
DIGEST_LIST_LIMIT_MAX = 200
EXCERPT_MAX_CHARS = 160

_ATX_HEADING_RE = re.compile(r"^#{1,6}(\s|$)")
_BLOCKQUOTE_PREFIX_RE = re.compile(r"^(?:>\s*)+")
_STRUCTURE_ONLY = "-=*_`~ \t"


def _first_paragraph(body: str) -> str:
    """The first run of text lines of a body; headings and rules are not text."""
    lines: list[str] = []
    for raw in body.splitlines():
        line = _BLOCKQUOTE_PREFIX_RE.sub("", raw.strip())
        if _ATX_HEADING_RE.match(line) or not line.strip(_STRUCTURE_ONLY):
            if lines:
                break
            continue
        lines.append(line)
    return " ".join(lines)


def _excerpt(abstract: str, body: str) -> str:
    """A short preview: the stored abstract, else the body's first paragraph."""
    text = " ".join(abstract.split()) or " ".join(_first_paragraph(body).split())
    if len(text) > EXCERPT_MAX_CHARS:
        return text[:EXCERPT_MAX_CHARS] + "…"
    return text


def _list_item(digest: AdmittedDigest) -> dict[str, Any]:
    abstract = str(digest.descriptive.get("abstract") or "")
    return {
        "digest_id": digest.id,
        "rel_path": digest.rel_path,
        "date": digest.date,
        "display_label": digest.display_label,
        "excerpt": _excerpt(abstract, digest.file.body),
        "abstract": abstract,
    }


def _validated_range(date_from: Any, date_to: Any) -> tuple[str | None, str | None]:
    start = None if date_from is None else parse_calendar_day(date_from, field="date_from")
    end = None if date_to is None else parse_calendar_day(date_to, field="date_to")
    if start is not None and end is not None and start > end:
        raise InvalidDigestInput(
            "date_from must not be after date_to",
            {"field": "date_from", "value": start, "date_to": end},
        )
    return start, end


def list_digests(
    *,
    limit: int = DIGEST_LIST_DEFAULT_LIMIT,
    offset: int = 0,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    """``digest list``: newest day first, inclusive date bounds (never a write)."""
    try:
        if not DIGEST_LIST_LIMIT_MIN <= limit <= DIGEST_LIST_LIMIT_MAX:
            raise InvalidDigestInput(
                f"--limit must be between {DIGEST_LIST_LIMIT_MIN} and {DIGEST_LIST_LIMIT_MAX}",
                {"field": "limit", "value": limit},
            )
        if offset < 0:
            raise InvalidDigestInput("--offset must be >= 0", {"field": "offset", "value": offset})
        start, end = _validated_range(date_from, date_to)
    except InvalidDigestInput as exc:
        return error_envelope(
            ErrorCode.INVALID_INPUT,
            str(exc),
            exc.details,
            "fix the named argument and retry; nothing was written",
        )

    scan = scan_digest_admission()
    matched = sorted(
        (
            digest
            for digest in scan.admitted
            if (start is None or digest.date >= start) and (end is None or digest.date <= end)
        ),
        key=lambda digest: digest.rel_path,
    )
    # A stable second sort keeps rel_path ascending within one day.
    matched.sort(key=lambda digest: digest.date, reverse=True)
    items = [_list_item(digest) for digest in matched[offset : offset + limit]]

    return success_envelope(
        {
            "command": "digest list",
            "total": len(matched),
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(items) < len(matched),
            "items": items,
            "scan": {
                "complete": scan.complete,
                "skipped": list(scan.skipped),
                "unreadable_paths": list(scan.unreadable_paths),
            },
        }
    )


__all__ = [
    "DIGEST_LIST_DEFAULT_LIMIT",
    "DIGEST_LIST_LIMIT_MAX",
    "DIGEST_LIST_LIMIT_MIN",
    "list_digests",
]
