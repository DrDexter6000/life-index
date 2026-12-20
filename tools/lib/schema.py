#!/usr/bin/env python3
"""
Life Index - Schema & Validation Utilities
元数据验证与迁移模块

从 frontmatter.py 提取的 schema 版本管理、字段验证、格式迁移逻辑。

Round 6 新增：链式迁移注册表 + MigrationResult dataclass。
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass as _dataclass
from dataclasses import field as _field
from datetime import date, datetime
from typing import Any, Callable

from tools.lib.entry_id import is_valid_entry_id
from tools.lib.journal_files import JournalFileKind
from tools.lib.topics import VALID_TOPICS

# Schema 版本（用于未来格式变更的向后兼容）
SCHEMA_VERSION = 3

# ---------------------------------------------------------------------------
# Digest front-matter rule (docs/ARCHITECTURE.md, *每种类的必需字段*)
# ---------------------------------------------------------------------------

# Optional Host-Agent-authored, attributed day-level descriptive fields
# (CHARTER v1.19.0 Revision 19). They are part of the closed key set: a digest
# may carry them, never any other key. A digest carrying any of them must also
# carry a valid ``written_by`` — the attribution is what keeps them the Host
# Agent's words and never the user's.
DIGEST_SCALAR_DESCRIPTIVE_FIELDS: tuple[str, ...] = (
    "title",
    "abstract",
    "location",
    "weather",
    "project",
)
DIGEST_LIST_DESCRIPTIVE_FIELDS: tuple[str, ...] = ("topic", "mood", "tags", "people")
DIGEST_DESCRIPTIVE_FIELDS: tuple[str, ...] = (
    *DIGEST_SCALAR_DESCRIPTIVE_FIELDS,
    *DIGEST_LIST_DESCRIPTIVE_FIELDS,
)

# The closed set of front-matter keys a day digest ever carries. A digest file
# carrying any other key is refused for rewrite instead of silently losing it.
# ``related_entries`` is the one structural relation field: unlike the nine
# descriptive fields it never requires ``written_by``, so a legacy 10-field
# digest without an attribution can still carry (and be linked through) it.
DIGEST_FIELDS = frozenset(
    {
        "schema_version",
        "kind",
        "level",
        "id",
        "revision",
        "date",
        "day_boundary",
        "inputs",
        "related_entries",
        "written_by",
        "written_at",
        *DIGEST_DESCRIPTIVE_FIELDS,
    }
)

DIGEST_REQUIRED_FIELDS = [
    "schema_version",
    "kind",
    "level",
    "id",
    "revision",
    "date",
    "day_boundary",
    "inputs",
    "written_at",
]

# A digest input entry names a fragment file; the id and fingerprint shapes are
# the ones the write path validates.
DIGEST_INPUT_PATH_RE = re.compile(
    r"^Journals/[0-9]{4}/[0-9]{2}/life-index_[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]+\.md$"
)
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_DAY_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_DAY_BOUNDARY_RE = re.compile(r"^([0-9]{2}):([0-9]{2})$")
_DIGEST_WRITTEN_BY_KEYS = ("persona", "harness", "model")

# A relation target names a canonical live file: a fragment or a day digest in
# its own month folder. Backslashes, ``..`` segments, ``.revisions/`` copies
# and derived indexes can never match, so the two shapes below are the whole
# rule (``validate_canonical_relation_target`` is its only implementation).
_DIGEST_RELATION_FRAGMENT_TARGET_RE = re.compile(
    r"^Journals/([0-9]{4})/([0-9]{2})/life-index_([0-9]{4}-[0-9]{2}-[0-9]{2})_[0-9]+\.md$"
)
_DIGEST_RELATION_DIGEST_TARGET_RE = re.compile(
    r"^Journals/([0-9]{4})/([0-9]{2})/digest_([0-9]{4}-[0-9]{2}-[0-9]{2})\.md$"
)
# A digest never links to more than this many entries.
DIGEST_RELATED_ENTRIES_MAX = 10

# Why one digest front-matter issue refuses a write. The caller reports these
# as the ``kind`` of each problem in its own envelope.
DIGEST_ISSUE_KINDS = frozenset(
    {
        "missing_fields",
        "unexpected_fields",
        "kind_mismatch",
        "level_mismatch",
        "date_mismatch",
        "bad_id",
        "bad_revision",
        "bad_field",
    }
)


# ---------------------------------------------------------------------------
# Migration chain framework (Round 6 Phase 1 Task 1)
# ---------------------------------------------------------------------------


@_dataclass
class MigrationResult:
    """Single migration step result — deterministic changes + agent-needed items."""

    metadata: dict
    deterministic_changes: list[str] = _field(default_factory=list)
    needs_agent: list[str] = _field(default_factory=list)


# Migration registry: (from_ver, to_ver) -> migration_func
_MIGRATIONS: dict[tuple[int, int], Callable[[dict, str], MigrationResult]] = {}


def register_migration(
    from_ver: int,
    to_ver: int,
) -> Callable[
    [Callable[[dict, str], MigrationResult]],
    Callable[[dict, str], MigrationResult],
]:
    """Decorator: register a version migration function."""

    def decorator(
        func: Callable[[dict, str], MigrationResult],
    ) -> Callable[[dict, str], MigrationResult]:
        _MIGRATIONS[(from_ver, to_ver)] = func
        return func

    return decorator


@register_migration(1, 2)
def _migrate_v1_to_v2(metadata: dict, content: str) -> MigrationResult:
    """v1→v2: add entities field."""
    changes: list[str] = []
    needs: list[str] = []

    if "entities" not in metadata:
        metadata["entities"] = []
        changes.append("added entities: []")

    # Check for semantic fields that need Agent backfill
    if not metadata.get("abstract") and not metadata.get("summary"):
        needs.append("abstract/summary missing — needs Agent extraction")
    if not metadata.get("mood"):
        needs.append("mood empty — needs Agent extraction from content")

    metadata["schema_version"] = 2
    return MigrationResult(
        metadata=metadata,
        deterministic_changes=changes,
        needs_agent=needs,
    )


@register_migration(2, 3)
def _migrate_v2_to_v3(metadata: dict, content: str) -> MigrationResult:
    """v2→v3: remove deprecated placeholder fields."""
    del content  # unused in deterministic migration

    changes: list[str] = []

    if "sentiment_score" in metadata:
        metadata.pop("sentiment_score", None)
        changes.append("removed sentiment_score")
    if "themes" in metadata:
        metadata.pop("themes", None)
        changes.append("removed themes")

    metadata["schema_version"] = 3
    return MigrationResult(metadata=metadata, deterministic_changes=changes)


def get_migration_chain(
    from_ver: int,
    to_ver: int,
) -> list[tuple[int, int, Callable[[dict, str], MigrationResult]]]:
    """Return ordered migration steps from *from_ver* to *to_ver*.

    Each step is a (from_ver, to_ver, func) triple.
    Raises ValueError when a required step is missing from the registry.
    """
    if from_ver == to_ver:
        return []

    chain: list[tuple[int, int, Callable[[dict, str], MigrationResult]]] = []
    current = from_ver
    while current < to_ver:
        next_ver = current + 1
        key = (current, next_ver)
        if key not in _MIGRATIONS:
            raise ValueError(f"no migration path from v{current} to v{next_ver}")
        chain.append((current, next_ver, _MIGRATIONS[key]))
        current = next_ver
    return chain


def run_migration_chain(metadata: dict, content: str = "") -> MigrationResult:
    """Execute the full migration chain for *metadata* up to SCHEMA_VERSION.

    Returns a MigrationResult with the final metadata, all deterministic changes
    collected, and all needs_agent items aggregated.
    """
    # Work on a copy to avoid mutating caller's dict
    working = dict(metadata)
    current_ver = working.get("schema_version", 1)

    if current_ver == SCHEMA_VERSION:
        return MigrationResult(metadata=working)

    # Future version: pin to current (matches legacy migrate_metadata behaviour)
    if current_ver > SCHEMA_VERSION:
        working["schema_version"] = SCHEMA_VERSION
        return MigrationResult(
            metadata=working,
            deterministic_changes=[f"pinned future v{current_ver} to v{SCHEMA_VERSION}"],
        )

    chain = get_migration_chain(current_ver, SCHEMA_VERSION)

    all_changes: list[str] = []
    all_needs: list[str] = []
    for _from_v, _to_v, func in chain:
        result = func(working, content)
        working = result.metadata
        all_changes.extend(result.deterministic_changes)
        all_needs.extend(result.needs_agent)

    return MigrationResult(
        metadata=working,
        deterministic_changes=all_changes,
        needs_agent=all_needs,
    )


def get_required_fields(kind: JournalFileKind | None = None) -> list[str]:
    """获取指定种类的必需字段列表。

    fragment 的唯一必需字段是 ``date``（标题、topic 等是解释，属于其他种类的
    文件）；day digest 的必需字段是 ``DIGEST_REQUIRED_FIELDS``。其余种类
    （derived_index / unknown）尚无规则，询问即抛 ``ValueError``。不传
    ``kind`` 时按 fragment 处理（既有调用方的默认）。规则的完整描述只在
    ``docs/ARCHITECTURE.md`` 的*每种类的必需字段*一节。
    """
    resolved = JournalFileKind.FRAGMENT if kind is None else JournalFileKind(kind)
    if resolved is JournalFileKind.FRAGMENT:
        return ["date"]
    if resolved is JournalFileKind.DIGEST:
        return list(DIGEST_REQUIRED_FIELDS)
    raise ValueError(f"no required-fields rule is defined for kind {resolved.value!r}")


def _digest_issue(kind: str, field: str, message: str) -> dict[str, str]:
    """One digest front-matter issue: level, field, message and its kind."""
    return {"level": "error", "field": field, "message": message, "kind": kind}


def _digest_input_problem(value: Any) -> str | None:
    """Why one ``inputs`` entry is not ``{id, path, sha256}``, or ``None``."""
    if not isinstance(value, dict):
        return "must be a mapping with exactly id, path and sha256"
    if set(value) != {"id", "path", "sha256"}:
        return "must have exactly the keys id, path and sha256"
    fragment_id = value.get("id")
    if not is_valid_entry_id(fragment_id):
        return "id must be 32 lowercase hexadecimal characters"
    path = value.get("path")
    if not (isinstance(path, str) and DIGEST_INPUT_PATH_RE.match(path)):
        return "path must be a fragment rel_path (Journals/YYYY/MM/life-index_YYYY-MM-DD_N.md)"
    sha256 = value.get("sha256")
    if not (isinstance(sha256, str) and _SHA256_RE.match(sha256)):
        return "sha256 must be 64 lowercase hexadecimal characters"
    return None


def validate_canonical_relation_target(path: str) -> str | None:
    """Why ``path`` is not a canonical live relation target, or ``None``.

    The one shared rule for every ``related_entries`` item of a day digest (and
    every ``digest link --add`` path): the only accepted shapes are a live
    fragment (``Journals/YYYY/MM/life-index_YYYY-MM-DD_N.md``) or a day digest
    (``Journals/YYYY/MM/digest_YYYY-MM-DD.md``), each in its own month folder.
    Anything else is rejected by the two shapes themselves: backslash
    separators, ``..`` segments, ``.revisions/`` copies and derived-index names
    never match, and the folder ``YYYY/MM`` must equal the filename date's own
    year and month on a real calendar date (``date.fromisoformat``).

    Returns ``None`` exactly when the path is acceptable; otherwise one
    human-readable reason string the caller reports verbatim.
    """
    if not isinstance(path, str) or not path:
        return "relation target must be a non-empty string"
    if "\\" in path:
        return "relation target must use '/' separators, not backslashes"
    if ".." in path:
        return "relation target must not contain '..'"
    match = _DIGEST_RELATION_FRAGMENT_TARGET_RE.match(
        path
    ) or _DIGEST_RELATION_DIGEST_TARGET_RE.match(path)
    if match is None:
        return (
            "relation target must be a canonical live path"
            " (Journals/YYYY/MM/life-index_YYYY-MM-DD_N.md"
            " or Journals/YYYY/MM/digest_YYYY-MM-DD.md)"
        )
    folder_year, folder_month, day_text = match.group(1), match.group(2), match.group(3)
    try:
        parsed = date.fromisoformat(day_text)
    except ValueError:
        return f"relation target date is not a real calendar date: {day_text}"
    if f"{parsed.year:04d}" != folder_year or f"{parsed.month:02d}" != folder_month:
        return (
            f"relation target folder {folder_year}/{folder_month} does not match"
            f" its filename date {day_text}"
        )
    return None


def digest_self_relation_path(filename_date: str) -> str:
    """The canonical ``rel_path`` a day digest of ``filename_date`` lives at."""
    return (
        f"Journals/{filename_date[:4]}/{filename_date[5:7]}/"
        f"digest_{filename_date}.md"
    )


def _digest_related_entries_issues(
    value: Any, filename_date: str | None
) -> list[dict[str, str]]:
    """Issues of the structural ``related_entries`` relation list of a digest.

    The list must be non-empty (an empty list is stored by omission, never as
    a key), at most :data:`DIGEST_RELATED_ENTRIES_MAX` items without
    duplicates, every item a canonical live path
    (:func:`validate_canonical_relation_target`), and never a self-link to the
    digest's own canonical path when the filename date is known. Unlike the
    nine descriptive fields, carrying this field never requires
    ``written_by``.
    """
    issues: list[dict[str, str]] = []
    if not isinstance(value, list) or not value:
        return [
            _digest_issue(
                "bad_field",
                "related_entries",
                "related_entries must be a non-empty list of canonical relation targets"
                " (omit the key entirely when there are none)",
            )
        ]
    if len(value) > DIGEST_RELATED_ENTRIES_MAX:
        issues.append(
            _digest_issue(
                "bad_field",
                "related_entries",
                f"related_entries allows at most {DIGEST_RELATED_ENTRIES_MAX} items",
            )
        )
    seen: set[str] = set()
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item:
            issues.append(
                _digest_issue(
                    "bad_field",
                    "related_entries",
                    f"related_entries[{index}] must be a non-empty string",
                )
            )
            continue
        if item in seen:
            issues.append(
                _digest_issue(
                    "bad_field",
                    "related_entries",
                    f"related_entries[{index}] is a duplicate: {item}",
                )
            )
            continue
        seen.add(item)
        problem = validate_canonical_relation_target(item)
        if problem is not None:
            issues.append(
                _digest_issue(
                    "bad_field",
                    "related_entries",
                    f"related_entries[{index}] {problem}",
                )
            )
    if filename_date is not None:
        self_path = digest_self_relation_path(filename_date)
        if self_path in seen:
            issues.append(
                _digest_issue(
                    "bad_field",
                    "related_entries",
                    f"a digest must not link to itself: {self_path}",
                )
            )
    return issues


def _digest_written_at_problem(value: Any) -> str | None:
    """Why ``written_at`` is not an ISO 8601 date-time carrying an offset."""
    if not isinstance(value, str):
        return "written_at must be an ISO 8601 date-time string with an offset"
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return "written_at must be an ISO 8601 date-time string with an offset"
    if parsed.tzinfo is None:
        return "written_at must carry a UTC offset"
    return None


def _digest_written_by_issues(value: Any) -> list[dict[str, str]]:
    """Issues of the optional, self-reported ``written_by`` mapping."""
    if not isinstance(value, dict):
        return [
            _digest_issue("bad_field", "written_by", "written_by must be a mapping of 1-3 keys")
        ]
    issues: list[dict[str, str]] = []
    if not 1 <= len(value) <= 3:
        issues.append(
            _digest_issue("bad_field", "written_by", "written_by must carry between 1 and 3 keys")
        )
    for key, item in value.items():
        if key not in _DIGEST_WRITTEN_BY_KEYS:
            issues.append(
                _digest_issue(
                    "bad_field",
                    f"written_by.{key}",
                    "written_by accepts only persona, harness and model",
                )
            )
            continue
        if not isinstance(item, str) or not item.strip() or "\n" in item or "\r" in item:
            issues.append(
                _digest_issue(
                    "bad_field",
                    f"written_by.{key}",
                    "written_by values must be one non-blank line of text",
                )
            )
    return issues


def _digest_descriptive_scalar_problem(field: str, value: Any) -> str | None:
    """Why one optional descriptive scalar is not a non-empty single-line string."""
    if not isinstance(value, str):
        return f"{field} must be a single non-empty single-line string"
    if not value.strip() or "\n" in value or "\r" in value:
        return f"{field} must be a single non-empty single-line string"
    return None


def _digest_descriptive_list_issues(field: str, value: Any) -> list[dict[str, str]]:
    """Issues of one optional descriptive list field.

    The value must be a non-empty list of non-empty single-line strings; every
    ``topic`` item must additionally belong to the topic taxonomy
    (``tools.lib.topics.VALID_TOPICS``). A bare string is a bad value, never a
    one-item list: the shared serializer would otherwise split it on commas
    when rewriting, silently changing the stored value.
    """
    if not isinstance(value, list) or not value:
        return [
            _digest_issue(
                "bad_field", field, f"{field} must be a non-empty list of non-empty strings"
            )
        ]
    issues: list[dict[str, str]] = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip() or "\n" in item or "\r" in item:
            issues.append(
                _digest_issue(
                    "bad_field",
                    field,
                    f"{field} items must be non-empty single-line strings ({field}[{index}])",
                )
            )
    if field == "topic":
        for index, item in enumerate(value):
            if isinstance(item, str) and item.strip() and "\n" not in item and "\r" not in item:
                if item not in VALID_TOPICS:
                    issues.append(
                        _digest_issue(
                            "bad_field",
                            field,
                            f"{field}[{index}] is not a valid topic: {item}",
                        )
                    )
    return issues


def digest_descriptive_fields(metadata: Mapping[str, Any]) -> dict[str, Any]:
    """The optional descriptive fields one digest front-matter mapping carries.

    The one extraction every reader shares (``prepare``, ``write``, ``show``
    and the replay test): each of the nine optional descriptive keys that is
    present is reported exactly as stored, absent keys are omitted, and no
    value is guessed or defaulted. Presence alone is not validity — the shape
    rule is :func:`validate_digest_metadata`.
    """
    return {field: metadata[field] for field in DIGEST_DESCRIPTIVE_FIELDS if field in metadata}


def validate_digest_metadata(
    metadata: dict[str, Any], *, filename_date: str | None = None
) -> list[dict[str, str]]:
    """Validate day-digest front matter against the digest field rule.

    Returns one issue per problem, each a mapping with ``level`` (always
    ``"error"``: a digest violating the rule is refused, never merely warned
    about), ``field``, ``message``, and a stable ``kind`` from
    :data:`DIGEST_ISSUE_KINDS` that callers report verbatim. The rule itself
    lives in ``docs/ARCHITECTURE.md`` (*每种类的必需字段*); this function is
    its only implementation.

    ``filename_date`` is the day the digest filename carries; when supplied,
    the stored ``date`` must equal it, and both the stored date and the
    filename date must be real calendar dates (``date.fromisoformat``) — a
    ``digest_2026-02-30.md`` whose frontmatter repeats the impossible day is
    a problem file, never a digest the tools match on. An unknown key is an
    issue in its own right: the digest key set is closed. The nine optional
    descriptive fields (:data:`DIGEST_DESCRIPTIVE_FIELDS`) carry strict
    per-field shapes, and any of them present requires a valid ``written_by``
    (a legacy digest with none of them still allows omitting it). The
    structural ``related_entries`` list carries canonical live relation
    targets (:func:`validate_canonical_relation_target`) and never requires
    ``written_by``.
    """
    issues: list[dict[str, str]] = []
    for key in sorted(str(item) for item in metadata):
        if key not in DIGEST_FIELDS:
            issues.append(
                _digest_issue("unexpected_fields", key, f"unexpected digest field: {key}")
            )
    for field in DIGEST_REQUIRED_FIELDS:
        if field not in metadata:
            issues.append(
                _digest_issue("missing_fields", field, f"missing required digest field: {field}")
            )

    if "kind" in metadata and metadata["kind"] != "digest":
        issues.append(_digest_issue("kind_mismatch", "kind", 'kind must be exactly "digest"'))
    if "level" in metadata and metadata["level"] != "day":
        issues.append(_digest_issue("level_mismatch", "level", 'level must be exactly "day"'))

    if "id" in metadata:
        digest_id = metadata["id"]
        if not is_valid_entry_id(digest_id):
            issues.append(
                _digest_issue("bad_id", "id", "id must be 32 lowercase hexadecimal characters")
            )

    if "revision" in metadata:
        revision = metadata["revision"]
        if type(revision) is not int or revision < 1:
            issues.append(
                _digest_issue("bad_revision", "revision", "revision must be an integer ≥ 1")
            )

    if "schema_version" in metadata:
        schema_version = metadata["schema_version"]
        if type(schema_version) is not int:
            issues.append(
                _digest_issue("bad_field", "schema_version", "schema_version must be an integer")
            )

    if "date" in metadata:
        stored_date = metadata["date"]
        if not (isinstance(stored_date, str) and _DAY_DATE_RE.match(stored_date)):
            issues.append(_digest_issue("date_mismatch", "date", "date must be exactly YYYY-MM-DD"))
        else:
            try:
                date.fromisoformat(stored_date)
            except ValueError:
                issues.append(
                    _digest_issue(
                        "date_mismatch",
                        "date",
                        f"date is not a real calendar date: {stored_date}",
                    )
                )
            if filename_date is not None and stored_date != filename_date:
                issues.append(
                    _digest_issue(
                        "date_mismatch",
                        "date",
                        f"date {stored_date} does not match the filename date {filename_date}",
                    )
                )
    # The filename date is calendar-validated too, so a digest file named for
    # a day that does not exist is a reported problem (never a digest the
    # tools match on) even when the stored date is absent or differs. When
    # the stored date equals the filename date, the check above already
    # covers the same string.
    if filename_date is not None and filename_date != metadata.get("date"):
        try:
            date.fromisoformat(filename_date)
        except ValueError:
            issues.append(
                _digest_issue(
                    "date_mismatch",
                    "date",
                    f"filename date is not a real calendar date: {filename_date}",
                )
            )

    if "day_boundary" in metadata:
        boundary = metadata["day_boundary"]
        match = _DAY_BOUNDARY_RE.match(boundary) if isinstance(boundary, str) else None
        if match is None or int(match.group(1)) > 23 or int(match.group(2)) > 59:
            issues.append(
                _digest_issue("bad_field", "day_boundary", "day_boundary must be a canonical HH:MM")
            )

    if "inputs" in metadata:
        inputs = metadata["inputs"]
        if not isinstance(inputs, list):
            issues.append(_digest_issue("bad_field", "inputs", "inputs must be a list"))
        else:
            for index, entry in enumerate(inputs):
                problem = _digest_input_problem(entry)
                if problem is not None:
                    issues.append(
                        _digest_issue("bad_field", "inputs", f"inputs[{index}] {problem}")
                    )

    if "related_entries" in metadata:
        issues.extend(_digest_related_entries_issues(metadata["related_entries"], filename_date))

    if "written_at" in metadata:
        problem = _digest_written_at_problem(metadata["written_at"])
        if problem is not None:
            issues.append(_digest_issue("bad_field", "written_at", problem))

    if "written_by" in metadata:
        issues.extend(_digest_written_by_issues(metadata["written_by"]))

    descriptive_present = [field for field in DIGEST_DESCRIPTIVE_FIELDS if field in metadata]
    for field in DIGEST_SCALAR_DESCRIPTIVE_FIELDS:
        if field in metadata:
            problem = _digest_descriptive_scalar_problem(field, metadata[field])
            if problem is not None:
                issues.append(_digest_issue("bad_field", field, problem))
    for field in DIGEST_LIST_DESCRIPTIVE_FIELDS:
        if field in metadata:
            issues.extend(_digest_descriptive_list_issues(field, metadata[field]))
    if descriptive_present and "written_by" not in metadata:
        issues.append(
            _digest_issue(
                "missing_fields",
                "written_by",
                "a digest carrying descriptive fields"
                f" ({', '.join(descriptive_present)}) must be attributed: written_by"
                " is required",
            )
        )

    return issues


def get_recommended_fields() -> list[str]:
    """获取推荐字段列表"""
    return ["location", "weather", "mood", "people", "abstract", "topic"]


# 接受数据中已存在的形状——`YYYY-MM-DD`，或以 `T`/一个空格连接的 `HH:MM` 或
# `HH:MM:SS`（秒可带小数；可带 `Z` / `±HH:MM` 时区）。仅形状检查，不做日历校验。
# 规则归属 docs/ARCHITECTURE.md 的*每种类的必需字段*一节。
_DATE_SHAPE_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}"
    r"(?:[T ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]+)?)?(?:Z|[+-][0-9]{2}:[0-9]{2})?)?$"
)


def fragment_date_problem(value: Any) -> str | None:
    """Why ``value`` is not a writable fragment ``date`` value, or ``None``.

    The one shared value rule for a fragment's only required field
    (``docs/ARCHITECTURE.md`` §4.4, *每种类的必需字段*): the value must be a
    non-empty string matching the fragment date shape (``YYYY-MM-DD``, or that
    date joined by ``T``/a space to ``HH:MM[:SS[.fff]]``, optionally with
    ``Z`` / ``±HH:MM``), whose ``YYYY-MM-DD`` prefix is a real calendar date
    and whose time portion, when present, parses cleanly (``Z`` is read as
    ``+00:00``). ``edit`` refuses a deletion or a malformed value with this
    rule inside the file lock, so a fragment can never lose its only required
    field or carry a date no reader can place on a day.
    """
    if not isinstance(value, str):
        return f"date must be a string, not {type(value).__name__}"
    text = value.strip()
    if not text:
        return "date is required and cannot be deleted: it is a fragment's only required field"
    if not _DATE_SHAPE_RE.match(text):
        return f"date is not a valid date or date-time: {text}"
    try:
        date.fromisoformat(text[:10])
    except ValueError:
        return f"date is not a real calendar date: {text[:10]}"
    if len(text) > 10:
        datetime_text = text.replace(" ", "T", 1)
        if datetime_text.endswith("Z"):
            datetime_text = datetime_text[:-1] + "+00:00"
        try:
            datetime.fromisoformat(datetime_text)
        except ValueError:
            return f"date's time portion does not parse cleanly: {text}"
    return None


def validate_metadata(
    metadata: dict[str, Any], kind: JournalFileKind | None = None
) -> list[dict[str, str]]:
    """
    验证元数据完整性

    Returns:
        问题列表，每项包含 level, field, message
    """
    issues = []
    required = get_required_fields(kind)

    for field in required:
        if field not in metadata or not metadata[field]:
            issues.append(
                {
                    "level": "error",
                    "field": field,
                    "message": f"缺少必填字段: {field}",
                }
            )

    # 日期格式验证
    if "date" in metadata and metadata["date"]:
        date_str = str(metadata["date"])
        if not _DATE_SHAPE_RE.match(date_str):
            issues.append(
                {
                    "level": "warning",
                    "field": "date",
                    "message": f"日期格式可能不正确: {date_str}",
                }
            )

    # Schema 版本验证
    schema_version = metadata.get("schema_version")
    if schema_version is not None and schema_version != SCHEMA_VERSION:
        issues.append(
            {
                "level": "warning",
                "field": "schema_version",
                "message": f"Schema 版本不匹配: 文件={schema_version}, 当前={SCHEMA_VERSION}",
            }
        )

    entities = metadata.get("entities")
    if entities is not None and not (
        isinstance(entities, list) and all(isinstance(item, str) for item in entities)
    ):
        issues.append(
            {
                "level": "error",
                "field": "entities",
                "message": "entities 必须是字符串列表",
            }
        )

    links = metadata.get("links")
    if links is not None:
        if not isinstance(links, list) or not all(isinstance(item, str) for item in links):
            issues.append(
                {
                    "level": "error",
                    "field": "links",
                    "message": "links 必须是字符串列表",
                }
            )
        else:
            for link in links:
                if link and not re.match(r"^https?://", link):
                    issues.append(
                        {
                            "level": "warning",
                            "field": "links",
                            "message": f"links 可能不是合法 URL: {link}",
                        }
                    )

    related_entries = metadata.get("related_entries")
    if related_entries is not None:
        if not isinstance(related_entries, list) or not all(
            isinstance(item, str) for item in related_entries
        ):
            issues.append(
                {
                    "level": "error",
                    "field": "related_entries",
                    "message": "related_entries 必须是字符串列表",
                }
            )
        else:
            if len(related_entries) > 10:
                issues.append(
                    {
                        "level": "error",
                        "field": "related_entries",
                        "message": "related_entries 最多允许 10 项",
                    }
                )
            for entry in related_entries:
                if entry and not re.match(r"^Journals/.+\.md$", entry):
                    issues.append(
                        {
                            "level": "error",
                            "field": "related_entries",
                            "message": f"related_entries 路径无效: {entry}",
                        }
                    )

    return issues


def get_schema_version() -> int:
    """获取当前 schema 版本"""
    return SCHEMA_VERSION


def migrate_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    """
    迁移元数据到当前 schema 版本（向后兼容 wrapper）

    当读取旧版本 frontmatter 时，自动应用必要的迁移转换。
    内部调用 run_migration_chain()，仅返回 metadata dict。

    Args:
        metadata: 从文件解析的元数据

    Returns:
        迁移后的元数据（添加 schema_version 等）
    """
    result = run_migration_chain(metadata)
    return result.metadata
