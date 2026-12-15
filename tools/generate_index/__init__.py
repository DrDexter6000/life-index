#!/usr/bin/env python3
"""Life Index index generation utilities."""

import calendar
import hashlib
import logging
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, Iterable, List, Optional

if TYPE_CHECKING:
    from ..digest.admission import AdmittedDigest, DigestAdmissionScan

logger = logging.getLogger(__name__)

# The by-topic row shape written by tools/write_journal/index_updater.py
# (_build_entry): "- [YYYY-MM-DD] [title](Journals/....md)" optionally followed
# by " — summary". A row is stale only when its own (first) link target is
# gone; a journal path in its summary text, or in an ordinary prose line, is
# never a reason to drop anything.
_BY_TOPIC_ROW_PATTERN = re.compile(
    r"^- \[\d{4}-\d{2}-\d{2}\] \[[^\]]*\]\((?P<path>Journals/[^)]+\.md)\)(?: — .*)?$"
)


def get_journals_dir() -> Path:
    from ..lib.paths import get_journals_dir as _get_journals_dir

    return _get_journals_dir()


def get_user_data_dir() -> Path:
    from ..lib.paths import get_user_data_dir as _get_user_data_dir

    return _get_user_data_dir()


def _get_journals_dir() -> Path:
    return get_journals_dir()


def _get_user_data_dir() -> Path:
    return get_user_data_dir()


def _write_failed_response(
    message: str,
    details: dict[str, Any],
    suggestion: str,
) -> Dict[str, Any]:
    from ..lib.errors import ErrorCode, create_error_response

    return create_error_response(ErrorCode.WRITE_FAILED, message, details, suggestion)


def __getattr__(name: str) -> Any:
    if name == "materialize_entity_profiles":
        from .entity_profiles import materialize_entity_profiles

        return materialize_entity_profiles
    if name == "root_entities_section":
        from .entity_profiles import root_entities_section

        return root_entities_section
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _root_entities_section() -> str:
    from .entity_profiles import root_entities_section

    # The generated entity profile index is the only link target of this
    # section; without it the section would be a broken link, so it is left
    # out until the profiles have been materialized.
    if not (_get_user_data_dir() / "Entities" / "index.md").exists():
        return ""
    return root_entities_section()


def parse_frontmatter(file_path: Path) -> Dict[str, Any]:
    """Parse journal frontmatter via shared SSOT parser."""
    from ..lib.frontmatter import parse_journal_file

    result = parse_journal_file(file_path)
    if "_error" in result:
        return {}
    return result


def _ensure_list(value: Any) -> list[Any]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return value
    return []


def _frontmatter_names(value: Any) -> list[str]:
    if isinstance(value, dict):
        return [str(key) for key in value.keys()]
    return [str(item) for item in _ensure_list(value) if item]


def _last_day(year: int, month: int) -> int:
    return calendar.monthrange(year, month)[1]


def _frontmatter_value(value: Any) -> str:
    if isinstance(value, str):
        return f'"{value}"'
    if isinstance(value, dict):
        items = ", ".join(f"{key}: {value[key]}" for key in value)
        return f"{{{items}}}"
    if isinstance(value, list):
        return f"[{', '.join(str(item) for item in value)}]"
    return str(value)


def _build_frontmatter(data: Dict[str, Any]) -> str:
    lines = ["---"]
    for key, value in data.items():
        lines.append(f"{key}: {_frontmatter_value(value)}")
    lines.append("---")
    return "\n".join(lines)


def _extract_date_prefix(date_value: Any) -> str:
    if isinstance(date_value, str) and len(date_value) >= 10:
        return date_value[:10]
    return ""


def _relative_link(path_value: str) -> str:
    return path_value[2:] if path_value.startswith("./") else path_value


def _unique_preserve_order(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _aggregate_counts(journals: list[Dict[str, Any]], field: str) -> Dict[str, int]:
    counter: Counter[str] = Counter()
    for journal in journals:
        counter.update(str(item) for item in _ensure_list(journal.get(field)) if item)
    return dict(counter.most_common())


def _aggregate_scalar_counts(journals: list[Dict[str, Any]], field: str) -> Dict[str, int]:
    counter: Counter[str] = Counter()
    for journal in journals:
        value = journal.get(field)
        if isinstance(value, str) and value:
            counter.update([value])
    return dict(counter.most_common())


def _aggregate_unique(journals: list[Dict[str, Any]], field: str) -> list[str]:
    values: list[str] = []
    for journal in journals:
        values.extend(str(item) for item in _ensure_list(journal.get(field)) if item)
    return _unique_preserve_order(values)


def _aggregate_scalar_unique(journals: list[Dict[str, Any]], field: str) -> list[str]:
    values = [str(journal.get(field)) for journal in journals if journal.get(field)]
    return _unique_preserve_order(values)


def _aggregate_month_metadata(
    year: int,
    month: int,
    journals: list[Dict[str, Any]],
    digests: Optional[list[Dict[str, Any]]] = None,
    source_signature: Optional[str] = None,
) -> Dict[str, Any]:
    """The monthly index front-matter (CHARTER v1.19.0 C3/D2).

    ``entries`` counts user journal/fragment files only and is never inflated
    by digests. ``digests`` counts the month's admitted current day digests.
    ``topics`` / ``moods`` / ``locations`` / ``people`` / ``notable_tags``
    aggregate across the main-table journals (structured ``write`` journals
    and legacy entries — never the new-form raw fragments, which the compact
    ``## 原始碎片`` section links without a table row) and across the
    admitted digests, each doc contributing each value at most once.
    """
    digest_records = digests or []
    main_journals = [journal for journal in journals if not journal.get("new_form")]
    values = _aggregate_month_values(main_journals, digest_records)
    metadata: Dict[str, Any] = {
        "year": year,
        "month": month,
        "entries": len(journals),
        "digests": len(digest_records),
        "topics": values["topics"],
        "moods": values["moods"],
        "locations": values["locations"],
        "people": values["people"],
        "notable_tags": values["notable_tags"],
        "date_range": f"{year}-{month:02d}-01 — {year}-{month:02d}-{_last_day(year, month):02d}",
    }
    if source_signature:
        metadata["source_signature"] = source_signature
    return metadata


def _month_row(journal: Dict[str, Any]) -> str:
    date_text = _extract_date_prefix(journal.get("date"))
    day = date_text[5:] if date_text else "--"
    title = journal.get("display_label") or journal.get("title") or journal.get("file") or "未命名"
    link = _relative_link(journal.get("path", ""))
    topics = ", ".join(str(item) for item in _ensure_list(journal.get("topic"))) or "—"
    moods = ", ".join(str(item) for item in _ensure_list(journal.get("mood"))) or "—"
    location = str(journal.get("location") or "—")
    people = ", ".join(str(item) for item in _ensure_list(journal.get("people"))) or "—"
    return f"| {day} | [{title}]({link}) | {topics} | {moods} | {location} | {people} |"


_DIGEST_ROW_LABEL = "[整理稿]"


def _digest_month_row(record: Dict[str, Any]) -> str:
    """One ``[整理稿]`` digest day row of the monthly index main table."""
    day = record["date"][5:] if record.get("date") else "--"
    label = record.get("display_label") or record.get("title") or record.get("file") or "整理稿"
    link = _relative_link(record.get("path", ""))
    topics = ", ".join(str(item) for item in record.get("topic") or []) or "—"
    moods = ", ".join(str(item) for item in record.get("mood") or []) or "—"
    location = str(record.get("location") or "—")
    people = ", ".join(str(item) for item in record.get("people") or []) or "—"
    covered = f"（覆盖 {record.get('inputs_total', 0)} 条）"
    return (
        f"| {day} | [{_DIGEST_ROW_LABEL} {label}]({link}){covered} "
        f"| {topics} | {moods} | {location} | {people} |"
    )


def _raw_fragment_section(journals: list[Dict[str, Any]]) -> list[str]:
    """The compact ``## 原始碎片`` day-grouped link lines for raw fragments."""
    grouped: Dict[str, list[str]] = {}
    for journal in sorted(journals, key=lambda item: str(item.get("date", ""))):
        date_text = _extract_date_prefix(journal.get("date"))
        if not date_text:
            continue
        day = date_text[5:]
        title = (
            journal.get("display_label") or journal.get("title") or journal.get("file") or "未命名"
        )
        link = _relative_link(journal.get("path", ""))
        grouped.setdefault(day, []).append(f"[{title}]({link})")
    lines = ["## 原始碎片", ""]
    for day in sorted(grouped):
        lines.append(f"- **{day}**：{' · '.join(grouped[day])}")
    return lines


def _parse_index_frontmatter(file_path: Path) -> Dict[str, Any]:
    if not file_path.exists():
        return {}
    return parse_frontmatter(file_path) or {}


def _entry_label_fields(metadata: Dict[str, Any], journal_file: Path) -> Dict[str, str]:
    """Verbatim title, display label and day (the one date rule) for one entry."""
    # Lazy like the other lib imports in this module: any top-level tools.lib
    # import (frontmatter→yaml, or the tools.lib package init→config→yaml)
    # would print before the --json stdout guard can act.
    from ..lib.frontmatter import (
        empty_indexable_metadata,
        indexable_date,
        normalize_indexable_metadata,
    )
    from ..lib.journal_files import display_label

    indexable = normalize_indexable_metadata(metadata) or empty_indexable_metadata()
    title = indexable["title"]
    return {
        "title": title,
        "display_label": display_label(title, str(metadata.get("_body", "")), journal_file),
        "date": indexable_date(indexable, journal_file),
    }


def _count_month_entries(month_dir: Path) -> int:
    """Number of live entry files in one month directory (shared enumeration)."""
    from ..lib.journal_files import iter_journal_files

    return sum(1 for _path in iter_journal_files(month_dir))


# ---------------------------------------------------------------------------
# Current valid day digests (CHARTER v1.19.0 C3 projection)
# ---------------------------------------------------------------------------


def _scan_digest_admission() -> "DigestAdmissionScan":
    """The one shared digest admission scan (lazy: keeps --json stdout clean)."""
    from ..digest.admission import scan_digest_admission

    return scan_digest_admission()


def _month_digests(month_dir: Path) -> List["AdmittedDigest"]:
    """The admitted current day digests that live in one month folder."""
    return _scan_digest_admission().for_month_dir(month_dir)


def _month_has_canonical_digest(month_dir: Path) -> bool:
    """Whether the month folder holds a canonical ``digest_<YYYY-MM-DD>.md``.

    A cheap filename-only pre-filter (folder day + calendar validity) used to
    avoid skipping digest-only months during rebuilds; admission itself is
    decided by :func:`_month_digests` when the index is generated.
    """
    from ..lib.journal_files import digest_date_from_filename

    year_month = f"{month_dir.parent.name}-{month_dir.name}"
    for path in month_dir.glob("digest_*.md"):
        day = digest_date_from_filename(path)
        if day is not None and day.startswith(f"{year_month}-"):
            try:
                datetime.strptime(day, "%Y-%m-%d")
            except ValueError:
                continue
            return True
    return False


def _digest_record(admitted: "AdmittedDigest") -> Dict[str, Any]:
    """One admitted digest as the row/aggregation shape the month view uses."""
    metadata = admitted.metadata
    return {
        "date": admitted.date,
        "file": admitted.path.name,
        "path": f"./{admitted.path.name}",
        "title": admitted.title,
        "display_label": admitted.display_label,
        "topic": _unique_preserve_order(_ensure_list(metadata.get("topic"))),
        "mood": _unique_preserve_order(_ensure_list(metadata.get("mood"))),
        "people": _unique_preserve_order(_ensure_list(metadata.get("people"))),
        "tags": _unique_preserve_order(_ensure_list(metadata.get("tags"))),
        "location": str(metadata.get("location") or ""),
        "inputs_total": len(admitted.inputs),
    }


def _merge_digest_counts(counts: Dict[str, int], values: Iterable[str]) -> Dict[str, int]:
    """Add one contribution per distinct value (a digest counts once per value)."""
    merged = dict(counts)
    for value in _unique_preserve_order(values):
        merged[value] = merged.get(value, 0) + 1
    return merged


def _merge_digest_values(values: Iterable[str], extra: Iterable[str]) -> list[str]:
    return _unique_preserve_order([*values, *extra])


def _aggregate_month_values(
    journals: list[Dict[str, Any]], digest_records: list[Dict[str, Any]]
) -> Dict[str, Any]:
    """Topics/moods/locations/people/tags across the main-table docs.

    ``journals`` are the main-table journals (never the new-form raw
    fragments, whose compact section is link-only); each admitted digest
    contributes each of its values at most once.
    """
    topics = _aggregate_counts(journals, "topic")
    moods = _aggregate_counts(journals, "mood")
    for record in digest_records:
        topics = _merge_digest_counts(topics, record["topic"])
        moods = _merge_digest_counts(moods, record["mood"])
    locations = _aggregate_scalar_unique(journals, "location")
    people = _aggregate_unique(journals, "people")
    notable_tags = _aggregate_unique(journals, "tags")
    for record in digest_records:
        if record["location"]:
            locations = _merge_digest_values(locations, [record["location"]])
        people = _merge_digest_values(people, record["people"])
        notable_tags = _merge_digest_values(notable_tags, record["tags"])
    return {
        "topics": topics,
        "moods": moods,
        "locations": locations,
        "people": people,
        "notable_tags": notable_tags,
    }


def _month_source_signature(month_dir: Path, digests: list) -> str:
    """Deterministic hash over the month's user files and admitted digests.

    Covers file name + full bytes for every live ``life-index_*.md`` file and
    every admitted digest of the month, in stable path order, so a
    same-count rewrite or edit (a digest metadata-only rewrite included)
    still changes the signature and the stored summary can never serve stale
    aggregate values.
    """
    from ..lib.journal_files import iter_journal_files

    signature = hashlib.sha256()
    for path in sorted(iter_journal_files(month_dir)):
        signature.update(path.name.encode("utf-8"))
        signature.update(b"\0")
        try:
            signature.update(path.read_bytes())
        except OSError:
            signature.update(b"\0unreadable\0")
        signature.update(b"\0")
    for admitted in digests:
        signature.update(admitted.path.name.encode("utf-8"))
        signature.update(b"\0")
        try:
            signature.update(admitted.file.raw)
        except OSError:
            signature.update(b"\0unreadable\0")
        signature.update(b"\0")
    return signature.hexdigest()


def _read_month_summary(year: int, month_dir: Path) -> tuple[list[Dict[str, Any]], Dict[str, Any]]:
    from ..lib.journal_files import is_new_form_fragment

    month = month_dir.name
    index_path = month_dir / f"index_{year}-{month}.md"
    digests = _month_digests(month_dir)
    digest_records = [_digest_record(admitted) for admitted in digests]
    metadata = _parse_index_frontmatter(index_path)
    if metadata:
        entries = int(metadata.get("entries", 0) or 0)
        # A stored count is only trusted while it still matches the month's
        # entry files; a hand-added or hand-removed entry makes it stale, so
        # the month is recounted from its files instead.
        if entries == _count_month_entries(month_dir):
            stored_signature = metadata.get("source_signature")
            stored_digests = int(metadata.get("digests", 0) or 0)
            if stored_signature is not None:
                # A new-format summary (it carries a source signature) is only
                # trusted while the signature still covers exactly the
                # month's current user files and admitted digests — so a
                # same-count rewrite or a digest create/rewrite/delete can
                # never serve stale aggregate values.
                if stored_digests != len(
                    digest_records
                ) or stored_signature != _month_source_signature(month_dir, digests):
                    metadata = {}
            if metadata:
                topics_raw = metadata.get("topics")
                summary = {
                    "month": month,
                    "entries": entries,
                    "digests": stored_digests,
                    "topics": (
                        {str(k): int(v) for k, v in topics_raw.items()}
                        if isinstance(topics_raw, dict)
                        else {}
                    ),
                    "moods": _frontmatter_names(metadata.get("moods")),
                    "locations": _frontmatter_names(metadata.get("locations")),
                    "people": _frontmatter_names(metadata.get("people")),
                    "notable_tags": _frontmatter_names(metadata.get("notable_tags")),
                    "relative_path": f"{month}/index_{year}-{month}.md",
                }
                return [], summary

    journals = []
    for journal_file in sorted(month_dir.glob("life-index_*.md")):
        metadata = parse_frontmatter(journal_file)
        if metadata:
            journals.append(
                {
                    "file": journal_file.name,
                    "path": f"./{month}/{journal_file.name}",
                    "month": month,
                    "new_form": is_new_form_fragment(journal_file, metadata),
                    **_entry_label_fields(metadata, journal_file),
                    "tags": _ensure_list(metadata.get("tags")),
                    "project": metadata.get("project", ""),
                    "topic": _ensure_list(metadata.get("topic")),
                    "mood": _ensure_list(metadata.get("mood")),
                    "people": _ensure_list(metadata.get("people")),
                    "location": metadata.get("location", ""),
                    "abstract": metadata.get("abstract", ""),
                }
            )
    main_journals = [journal for journal in journals if not journal.get("new_form")]
    values = _aggregate_month_values(main_journals, digest_records)
    summary = {
        "month": month,
        "entries": len(journals),
        "digests": len(digest_records),
        "topics": values["topics"],
        "moods": list(values["moods"].keys()),
        "locations": values["locations"],
        "people": values["people"],
        "notable_tags": values["notable_tags"],
        "relative_path": f"{month}/index_{year}-{month}.md",
    }
    return journals, summary


def _read_year_summary(year_dir: Path) -> tuple[list[Dict[str, Any]], Dict[str, Any]]:
    year = int(year_dir.name)
    index_path = year_dir / f"index_{year}.md"
    metadata = _parse_index_frontmatter(index_path)
    if metadata:
        summary = {
            "year": year,
            "entries": int(metadata.get("entries", 0) or 0),
            "digests": int(metadata.get("digests", 0) or 0),
            "locations": _frontmatter_names(metadata.get("locations")),
            "topics": _frontmatter_names(metadata.get("topics")),
            "relative_path": f"Journals/{year}/index_{year}.md",
        }
        return [], summary

    journals = collect_year_journals(year)
    summary = {
        "year": year,
        "entries": len(journals),
        "digests": 0,
        "locations": _aggregate_scalar_unique(journals, "location"),
        "topics": list(_aggregate_counts(journals, "topic").keys()),
        "relative_path": f"Journals/{year}/index_{year}.md",
    }
    return journals, summary


def _count_topic_entries(topic_name: str) -> int:
    count = 0
    journals_dir = _get_journals_dir()
    for year_dir in sorted(journals_dir.iterdir()) if journals_dir.exists() else []:
        if not year_dir.is_dir() or not year_dir.name.isdigit():
            continue
        year = int(year_dir.name)
        journals = collect_year_journals(year)
        for journal in journals:
            if topic_name in {str(item) for item in _ensure_list(journal.get("topic"))}:
                count += 1
    return count


def collect_month_journals(year: int, month: int) -> list[Dict[str, Any]]:
    """Collect all journals in a given month."""
    from ..lib.journal_files import is_new_form_fragment

    journals: list[Dict[str, Any]] = []
    month_dir = _get_journals_dir() / str(year) / f"{month:02d}"

    if not month_dir.exists():
        logger.debug(f"目录不存在：{month_dir}")
        return journals

    for journal_file in sorted(month_dir.glob("life-index_*.md")):
        metadata = parse_frontmatter(journal_file)
        if metadata:
            journals.append(
                {
                    "file": journal_file.name,
                    "path": f"./{journal_file.name}",
                    "new_form": is_new_form_fragment(journal_file, metadata),
                    **_entry_label_fields(metadata, journal_file),
                    "tags": _ensure_list(metadata.get("tags")),
                    "project": metadata.get("project", ""),
                    "topic": _ensure_list(metadata.get("topic")),
                    "mood": _ensure_list(metadata.get("mood")),
                    "people": _ensure_list(metadata.get("people")),
                    "location": metadata.get("location", ""),
                    "abstract": metadata.get("abstract", ""),
                }
            )

    return journals


def collect_year_journals(year: int) -> list[Dict[str, Any]]:
    """Collect all journals in a given year."""
    from ..lib.journal_files import is_new_form_fragment

    journals: list[Dict[str, Any]] = []
    year_dir = _get_journals_dir() / str(year)

    if not year_dir.exists():
        logger.debug(f"目录不存在：{year_dir}")
        return journals

    for month_dir in sorted(year_dir.iterdir()):
        if not month_dir.is_dir() or not month_dir.name.isdigit():
            continue
        for journal_file in sorted(month_dir.glob("life-index_*.md")):
            metadata = parse_frontmatter(journal_file)
            if metadata:
                journals.append(
                    {
                        "file": journal_file.name,
                        "path": f"./{month_dir.name}/{journal_file.name}",
                        "month": month_dir.name,
                        "new_form": is_new_form_fragment(journal_file, metadata),
                        **_entry_label_fields(metadata, journal_file),
                        "tags": _ensure_list(metadata.get("tags")),
                        "project": metadata.get("project", ""),
                        "topic": _ensure_list(metadata.get("topic")),
                        "mood": _ensure_list(metadata.get("mood")),
                        "people": _ensure_list(metadata.get("people")),
                        "location": metadata.get("location", ""),
                        "abstract": metadata.get("abstract", ""),
                    }
                )

    return journals


def generate_monthly_index_content(
    year: int,
    month: int,
    journals: list[Dict[str, Any]],
    digests: Optional[list[Dict[str, Any]]] = None,
    source_signature: Optional[str] = None,
) -> str:
    """Generate monthly index markdown (D2 two-section layout).

    The main ``## 条目列表`` table keeps the legacy rows for structured
    ``write`` journals and legacy entries, plus one ``[整理稿]`` row per
    admitted digest. New-form raw fragments (``is_new_form_fragment``) move to
    the compact ``## 原始碎片`` section so a month no longer renders an empty
    six-column ``—`` wall for them while every raw fragment stays linked.
    """
    digest_records = list(digests or [])
    main_journals = [journal for journal in journals if not journal.get("new_form")]
    raw_fragments = [journal for journal in journals if journal.get("new_form")]
    metadata = _aggregate_month_metadata(year, month, journals, digest_records, source_signature)
    lines = [
        _build_frontmatter(metadata),
        "",
        f"# {year}-{month:02d} 月度索引",
        "",
        "## 条目列表",
        "",
        "| 日期 | 标题 | 主题 | 情绪 | 地点 | 人物 |",
        "|------|------|------|------|------|------|",
    ]

    rows: list[tuple[tuple[str, int], str]] = [
        ((str(journal.get("date", ""))[:10], 0), _month_row(journal))
        for journal in sorted(main_journals, key=lambda item: str(item.get("date", "")))
    ]
    rows.extend(
        ((str(record.get("date", ""))[:10], 1), _digest_month_row(record))
        for record in sorted(digest_records, key=lambda item: str(item.get("date", "")))
    )
    for _key, row in sorted(rows, key=lambda item: item[0]):
        lines.append(row)

    if not rows:
        lines.append("| — | — | — | — | — | — |")

    if raw_fragments:
        lines.extend(["", *_raw_fragment_section(raw_fragments)])

    lines.extend(
        [
            "",
            "## 月度回顾",
            "",
            "> *(由月度报告填写——`generate_index` 不生成此段)*",
            "",
            "---",
        ]
    )
    if digest_records:
        lines.append(
            f"*Total: {len(journals)} entries · {len(digest_records)} digests · "
            f"Last updated: {datetime.now().strftime('%Y-%m-%d')}*"
        )
    else:
        lines.append(
            f"*Total: {len(journals)} entries · "
            f"Last updated: {datetime.now().strftime('%Y-%m-%d')}*"
        )
    return "\n".join(lines)


def generate_yearly_index_content(
    year: int,
    journals: list[Dict[str, Any]],
    monthly_summaries: list[Dict[str, Any]],
    total_entries: Optional[int] = None,
    total_digests: Optional[int] = None,
) -> str:
    """Generate yearly index markdown.

    The year's ``entries`` / ``digests`` / ``topics`` / ``moods`` /
    ``locations`` / ``people`` / ``notable_tags`` aggregate from **all** month
    summaries (fast-path and fallback alike), so a year no longer loses its
    topics when every month served a cached summary.
    """
    _ = journals  # aggregation comes from the month summaries, fast or recounted
    entry_total = total_entries if total_entries is not None else len(journals)
    digest_total = (
        total_digests
        if total_digests is not None
        else sum(int(summary.get("digests", 0) or 0) for summary in monthly_summaries)
    )
    topics: Dict[str, int] = {}
    moods: Dict[str, int] = {}
    locations: list[str] = []
    people: list[str] = []
    notable_tags: list[str] = []
    for summary in sorted(monthly_summaries, key=lambda item: item["month"]):
        for name, count in (summary.get("topics") or {}).items():
            topics[str(name)] = topics.get(str(name), 0) + int(count)
        for mood in summary.get("moods", []):
            moods[str(mood)] = moods.get(str(mood), 0) + 1
        locations = _merge_digest_values(locations, summary.get("locations", []))
        people = _merge_digest_values(people, summary.get("people", []))
        notable_tags = _merge_digest_values(notable_tags, summary.get("notable_tags", []))

    metadata: Dict[str, Any] = {
        "year": year,
        "entries": entry_total,
        "digests": digest_total,
        "topics": topics,
        "moods": moods,
        "locations": locations,
        "people": people,
        "notable_tags": notable_tags,
    }
    lines = [
        _build_frontmatter(metadata),
        "",
        f"# {year} 年度索引",
        "",
        "## 月度总览",
        "",
        "| 月份 | 条目 | 全部情绪 | 全部地点 | 全部标签 |",
        "|------|------|---------|---------|---------|",
    ]

    for summary in sorted(monthly_summaries, key=lambda item: item["month"]):
        month = summary["month"]
        moods_text = ", ".join(str(item) for item in summary.get("moods", [])) or "—"
        locations_text = ", ".join(str(item) for item in summary.get("locations", [])) or "—"
        tags_text = ", ".join(str(item) for item in summary.get("notable_tags", [])) or "—"
        lines.append(
            f"| [{month}]({summary['relative_path']}) "
            f"| {summary['entries']} | {moods_text} | {locations_text} | {tags_text} |"
        )

    if not monthly_summaries:
        lines.append("| — | 0 | — | — | — |")

    lines.extend(
        [
            "",
            "## 年度回顾",
            "",
            "> *(由年度报告填写——`generate_index` 不生成此段)*",
            "",
            "---",
        ]
    )
    if digest_total:
        lines.append(f"*Total: {entry_total} entries · {digest_total} digests*")
    else:
        lines.append(f"*Total: {entry_total} entries*")
    return "\n".join(lines)


def generate_root_index_content(
    *,
    yearly_summaries: list[Dict[str, Any]],
    topic_summaries: list[Dict[str, Any]],
    total_entries: int,
    date_range: str,
) -> str:
    """Generate root INDEX markdown."""
    lines = [
        _build_frontmatter({"total_entries": total_entries, "date_range": date_range}),
        "",
        "# Life Index",
        "",
        "> 个人人生日志系统 · 始于 2025",
    ]
    entities_section = _root_entities_section()
    if entities_section:
        lines.extend(["", entities_section])
    lines.extend(
        [
            "",
            "## 日志总览",
            "",
            "| 年份 | 条目 | 全部地点 | 全部主题 |",
            "|------|------|---------|---------|",
        ]
    )
    for summary in sorted(yearly_summaries, key=lambda item: item["year"], reverse=True):
        locations = ", ".join(summary.get("locations", [])) or "—"
        topics = ", ".join(summary.get("topics", [])) or "—"
        lines.append(
            f"| [{summary['year']}]({summary['relative_path']}) "
            f"| {summary['entries']} | {locations} | {topics} |"
        )

    lines.extend(["", "## 主题维度", ""])
    for topic in sorted(topic_summaries, key=lambda item: item["name"]):
        lines.append(
            f"- [{topic['file']}](by-topic/{topic['file']}) · {topic['name']} · ({topic['count']})"
        )

    lines.extend(
        [
            "",
            "---",
            f"*Last updated: {datetime.now().strftime('%Y-%m-%d')} "
            f"· Total entries: {total_entries}*",
        ]
    )
    return "\n".join(lines)


def generate_monthly_index(year: int, month: int, dry_run: bool = False) -> Dict[str, Any]:
    """Generate monthly index file."""
    result: Dict[str, Any] = {
        "success": False,
        "type": "monthly",
        "year": year,
        "month": month,
        "output_path": None,
        "journal_count": 0,
        "digest_count": 0,
        "updated": False,
        "error": None,
    }

    try:
        month_dir = _get_journals_dir() / str(year) / f"{month:02d}"
        output_path = month_dir / f"index_{year}-{month:02d}.md"
        journals = collect_month_journals(year, month)
        digests = _month_digests(month_dir)
        result["journal_count"] = len(journals)
        result["digest_count"] = len(digests)

        if not journals and not digests:
            result["success"] = True
            result["message"] = f"{year}年{month:02d}月没有日志记录"
            return result

        content = generate_monthly_index_content(
            year,
            month,
            journals,
            [_digest_record(admitted) for admitted in digests],
            source_signature=_month_source_signature(month_dir, digests),
        )
        result["output_path"] = str(output_path)

        if dry_run:
            result["success"] = True
            result["message"] = f"[预览] 将生成月度索引：{output_path}"
            return result

        month_dir.mkdir(parents=True, exist_ok=True)
        output_path.write_text(content, encoding="utf-8")
        result["updated"] = True
        result["success"] = True
        result["message"] = f"月度索引已保存：{output_path}"
    except (IOError, OSError) as e:
        logger.error(f"写入月度索引失败：{e}")
        return _write_failed_response(
            f"写入月度索引失败：{e}",
            {"year": year, "month": month},
            "请检查目录权限或磁盘空间",
        )

    return result


def generate_yearly_index(year: int, dry_run: bool = False) -> Dict[str, Any]:
    """Generate yearly index file."""
    result: Dict[str, Any] = {
        "success": False,
        "type": "yearly",
        "year": year,
        "output_path": None,
        "journal_count": 0,
        "digest_count": 0,
        "updated": False,
        "error": None,
    }

    try:
        year_dir = _get_journals_dir() / str(year)
        output_path = year_dir / f"index_{year}.md"
        journals: list[Dict[str, Any]] = []
        monthly_summaries: list[Dict[str, Any]] = []

        if year_dir.exists():
            for month_dir in sorted(year_dir.iterdir()):
                if not month_dir.is_dir() or not month_dir.name.isdigit():
                    continue
                fallback_journals, summary = _read_month_summary(year, month_dir)
                journals.extend(fallback_journals)
                monthly_summaries.append(summary)

        result["journal_count"] = sum(summary["entries"] for summary in monthly_summaries)
        result["digest_count"] = sum(
            int(summary.get("digests", 0) or 0) for summary in monthly_summaries
        )

        if result["journal_count"] == 0 and result["digest_count"] == 0:
            result["success"] = True
            result["message"] = f"{year}年没有日志记录"
            return result

        content = generate_yearly_index_content(
            year,
            journals,
            monthly_summaries,
            total_entries=result["journal_count"],
            total_digests=result["digest_count"],
        )
        result["output_path"] = str(output_path)

        if dry_run:
            result["success"] = True
            result["message"] = f"[预览] 将生成年度索引：{output_path}"
            return result

        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(content, encoding="utf-8")
        result["updated"] = True
        result["success"] = True
        result["message"] = f"年度索引已保存：{output_path}"
    except (IOError, OSError) as e:
        logger.error(f"写入年度索引失败：{e}")
        return _write_failed_response(
            f"写入年度索引失败：{e}",
            {"year": year},
            "请检查目录权限或磁盘空间",
        )

    return result


def generate_root_index(dry_run: bool = False) -> Dict[str, Any]:
    """Generate root INDEX.md file."""
    result: Dict[str, Any] = {
        "success": False,
        "type": "root",
        "output_path": None,
        "journal_count": 0,
        "updated": False,
        "error": None,
    }

    try:
        output_path = _get_user_data_dir() / "INDEX.md"
        yearly_summaries: list[Dict[str, Any]] = []
        fallback_journals: list[Dict[str, Any]] = []

        journals_dir = _get_journals_dir()
        if journals_dir.exists():
            for year_dir in sorted(journals_dir.iterdir(), reverse=True):
                if not year_dir.is_dir() or not year_dir.name.isdigit():
                    continue
                journals, summary = _read_year_summary(year_dir)
                fallback_journals.extend(journals)
                yearly_summaries.append(summary)

        total_entries = sum(summary["entries"] for summary in yearly_summaries)
        result["journal_count"] = total_entries
        if total_entries == 0:
            result["success"] = True
            result["message"] = "没有日志记录"
            return result

        years = sorted((summary["year"] for summary in yearly_summaries))
        date_range = f"{years[0]}-01 — {years[-1]}-12"
        if years:
            latest_year = years[-1]
            latest_year_dir = _get_journals_dir() / str(latest_year)
            month_names = (
                sorted(
                    month_dir.name
                    for month_dir in latest_year_dir.iterdir()
                    if month_dir.is_dir() and month_dir.name.isdigit()
                )
                if latest_year_dir.exists()
                else []
            )
            if month_names:
                date_range = f"{years[0]}-01 — {latest_year}-{month_names[-1]}"

        by_topic_dir = _get_user_data_dir() / "by-topic"
        topic_summaries: list[Dict[str, Any]] = []
        if by_topic_dir.exists():
            for topic_file in sorted(by_topic_dir.glob("主题_*.md")):
                topic_name = topic_file.stem.replace("主题_", "")
                count = _count_topic_entries(topic_name)
                topic_summaries.append(
                    {"name": topic_name, "file": topic_file.name, "count": count}
                )

        content = generate_root_index_content(
            yearly_summaries=yearly_summaries,
            topic_summaries=topic_summaries,
            total_entries=total_entries,
            date_range=date_range,
        )
        result["output_path"] = str(output_path)

        if dry_run:
            result["success"] = True
            result["message"] = f"[预览] 将生成根索引：{output_path}"
            return result

        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(content, encoding="utf-8")
        result["updated"] = True
        result["success"] = True
        result["message"] = f"根索引已保存：{output_path}"
    except (IOError, OSError) as e:
        logger.error(f"写入根索引失败：{e}")
        return _write_failed_response(
            f"写入根索引失败：{e}",
            {},
            "请检查目录权限或磁盘空间",
        )

    return result


def _prune_stale_by_topic_links(*, dry_run: bool) -> tuple[int, int, list[Dict[str, Any]]]:
    """Drop stale rows from the derived by-topic pages.

    ``by-topic/*.md`` pages are append-only compatibility views written by the
    journal writers. Only a line with the exact writer row shape is a
    candidate, and it is dropped only when that row's own journal link target
    is gone; every other line is kept byte-for-byte (the page is decoded and
    split without normalizing its line endings). A rewritten page goes through
    the shared existing-file replacement primitive (which keeps the page's mode
    and replaces atomically); a page is never deleted.

    Safety: a page that is itself a symbolic link, or whose resolved path is
    inside the journals tree or outside the data directory, is never touched —
    this step may only rewrite real derived pages. Such a page, and a page
    that cannot be decoded or replaced, is left exactly as it is and reported
    in the errors; the remaining pages are still processed.

    Returns ``(pages_changed, links_dropped, errors)``.
    """
    from ..lib.journal_rewrite import replace_journal_bytes

    data_dir = _get_user_data_dir()
    by_topic_dir = data_dir / "by-topic"
    if not by_topic_dir.is_dir():
        return (0, 0, [])

    resolved_data_dir = data_dir.resolve()
    resolved_journals_dir = _get_journals_dir().resolve()
    pages_changed = 0
    links_dropped = 0
    errors: list[Dict[str, Any]] = []
    for page_path in sorted(by_topic_dir.glob("*.md")):
        rel_path = page_path.relative_to(data_dir).as_posix()
        if page_path.is_symlink():
            errors.append(
                _write_failed_response(
                    f"by-topic 页面是符号链接，未改动：{rel_path}",
                    {"path": rel_path},
                    "by-topic 只能包含派生页面；请检查该链接指向的内容",
                )
            )
            continue
        resolved_page = page_path.resolve()
        if resolved_page.is_relative_to(resolved_journals_dir) or not resolved_page.is_relative_to(
            resolved_data_dir
        ):
            errors.append(
                _write_failed_response(
                    f"by-topic 页面解析到派生区域之外，未改动：{rel_path}",
                    {"path": rel_path},
                    "by-topic 只能包含派生页面；请检查 by-topic 是否链接/接入了 Journals 或其他数据",
                )
            )
            continue
        try:
            text = page_path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            errors.append(
                _write_failed_response(
                    f"by-topic 页面无法读取，未改动：{rel_path}",
                    {"path": rel_path},
                    "请检查文件编码与权限；该页面保持原样",
                )
            )
            continue
        kept_lines: list[str] = []
        dropped = 0
        for line in text.splitlines(keepends=True):
            row = _BY_TOPIC_ROW_PATTERN.match(line.rstrip("\r\n"))
            if row is None or (data_dir / row.group("path")).exists():
                kept_lines.append(line)
            else:
                dropped += 1
        if not dropped:
            continue
        if not dry_run:
            try:
                replace_journal_bytes(page_path, "".join(kept_lines).encode("utf-8"))
            except OSError:
                errors.append(
                    _write_failed_response(
                        f"by-topic 页面重写失败：{rel_path}",
                        {"path": rel_path},
                        "请检查文件权限或磁盘空间；该页面保持原样，其余页面继续处理",
                    )
                )
                continue
        pages_changed += 1
        links_dropped += dropped
    return (pages_changed, links_dropped, errors)


def rebuild_index_tree(dry_run: bool = False) -> Dict[str, Any]:
    """Rebuild monthly, yearly, and root indexes from journal files."""
    report: Dict[str, Any] = {
        "monthly_indexes_rebuilt": 0,
        "yearly_indexes_rebuilt": 0,
        "root_index_rebuilt": False,
        "by_topic_pages_changed": 0,
        "by_topic_links_dropped": 0,
        "errors": [],
    }

    journals_dir = _get_journals_dir()
    if not journals_dir.exists():
        # A missing journals tree is not evidence that every linked entry is
        # gone (the data directory may just be unmounted), so the append-only
        # by-topic pages are left alone here.
        root_result = generate_root_index(dry_run=dry_run)
        report["root_index_rebuilt"] = bool(root_result.get("success"))
        if not root_result.get("success"):
            report["errors"].append(root_result)
        return report

    years_with_journals: set[int] = set()

    for year_dir in sorted(journals_dir.iterdir()):
        if not year_dir.is_dir() or not year_dir.name.isdigit():
            continue

        year = int(year_dir.name)
        year_has_journals = False
        for month_dir in sorted(year_dir.iterdir()):
            if not month_dir.is_dir() or not month_dir.name.isdigit():
                continue

            month = int(month_dir.name)
            # A month holding only admitted day digests (no fragments at all)
            # still gets its monthly index — digests are projected, not
            # skipped. The filename check is a cheap pre-filter; admission is
            # decided when the index is generated.
            if not any(month_dir.glob("life-index_*.md")) and not _month_has_canonical_digest(
                month_dir
            ):
                continue

            year_has_journals = True
            monthly_result = generate_monthly_index(year, month, dry_run=dry_run)
            if monthly_result.get("success"):
                report["monthly_indexes_rebuilt"] += 1
            else:
                report["errors"].append(monthly_result)

        if year_has_journals:
            years_with_journals.add(year)

    for year in sorted(years_with_journals):
        yearly_result = generate_yearly_index(year, dry_run=dry_run)
        if yearly_result.get("success"):
            report["yearly_indexes_rebuilt"] += 1
        else:
            report["errors"].append(yearly_result)

    root_result = generate_root_index(dry_run=dry_run)
    report["root_index_rebuilt"] = bool(root_result.get("success"))
    if not root_result.get("success"):
        report["errors"].append(root_result)

    pages_changed, links_dropped, prune_errors = _prune_stale_by_topic_links(dry_run=dry_run)
    report["by_topic_pages_changed"] = pages_changed
    report["by_topic_links_dropped"] = links_dropped
    report["errors"].extend(prune_errors)

    return report


generate_monthly_abstract_content = generate_monthly_index_content
generate_yearly_abstract_content = generate_yearly_index_content
generate_monthly_abstract = generate_monthly_index
generate_yearly_abstract = generate_yearly_index


__all__ = [
    "parse_frontmatter",
    "collect_month_journals",
    "collect_year_journals",
    "generate_monthly_index_content",
    "generate_yearly_index_content",
    "generate_root_index_content",
    "generate_monthly_index",
    "generate_yearly_index",
    "generate_root_index",
    "materialize_entity_profiles",
    "rebuild_index_tree",
    "generate_monthly_abstract_content",
    "generate_yearly_abstract_content",
    "generate_monthly_abstract",
    "generate_yearly_abstract",
]
