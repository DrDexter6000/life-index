#!/usr/bin/env python3
"""Internal read-only Index Tree node enumeration for Life Index.

Provides IndexNode dataclass and enumerate_index_nodes() helper for navigating
the existing root/year/month Index Tree. This is an internal helper, not a
public CLI/API contract.
"""

from __future__ import annotations

import datetime
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Optional

from tools.digest.admission import AdmittedDigest, scan_digest_admission
from tools.lib.frontmatter import parse_frontmatter
from tools.lib.journal_files import (
    JournalFileKind,
    is_live_fragment_path,
    iter_journal_files_of_kind,
    month_source_signature,
)
from tools.lib.paths import get_journals_dir, get_user_data_dir


@dataclass(frozen=True)
class IndexNode:
    node_id: str
    level: str
    path: Path
    relative_path: str
    year: Optional[int]
    month: Optional[int]
    entry_count: int
    topics: Dict[str, int]
    date_range: str
    has_index: bool
    freshness: str

    def to_dict(self) -> dict:
        d = asdict(self)
        d["path"] = str(self.path)
        return d


_VALID_LEVELS = {"root", "year", "month", "all"}


def _ensure_list(value: Any) -> list[Any]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return value
    return []


def _aggregate_counts(journals: list[Dict[str, Any]], field: str) -> Dict[str, int]:
    counter: Counter[str] = Counter()
    for journal in journals:
        counter.update(str(item) for item in _ensure_list(journal.get(field)) if item)
    return dict(counter.most_common())


def build_month_node_ref(year_str: str, month_str: str) -> Optional[Dict[str, str]]:
    try:
        if len(year_str) != 4:
            return None
        year_int = int(year_str)
        month_int = int(month_str)
        if not (1 <= month_int <= 12):
            return None
    except (ValueError, IndexError):
        return None
    year = f"{year_int:04d}"
    month = f"{month_int:02d}"
    return {
        "type": "month",
        "node_id": f"month:{year}-{month}",
        "id": f"Journals/{year}/{month}",
        "path": f"Journals/{year}/{month}/index_{year}-{month}.md",
    }


def resolve_month_dir_from_ref(journals_dir: Path, ref: dict) -> Optional[Path]:
    ref_path = ref.get("path")
    if isinstance(ref_path, str) and ref_path:
        parent_parts = PurePosixPath(ref_path.replace("\\", "/")).parent.parts
        if len(parent_parts) == 3 and parent_parts[0] == "Journals":
            return journals_dir / parent_parts[1] / parent_parts[2]

    ref_id = ref.get("id")
    if isinstance(ref_id, str):
        id_parts = ref_id.replace("\\", "/").split("/")
        if len(id_parts) == 3 and id_parts[0] == "Journals":
            return journals_dir / id_parts[1] / id_parts[2]

    return None


def _parse_index_frontmatter(file_path: Path) -> dict:
    return _parse_file_frontmatter(file_path)


def _parse_file_frontmatter(file_path: Path) -> dict:
    if not file_path.exists():
        return {}
    try:
        with file_path.open("r", encoding="utf-8") as handle:
            if handle.readline().strip() != "---":
                return {}
            lines: list[str] = []
            for line in handle:
                if line.strip() == "---":
                    metadata, _ = parse_frontmatter("---\n" + "".join(lines) + "---\n")
                    return metadata
                lines.append(line)
    except (OSError, UnicodeDecodeError):
        return {}
    return {}


def _collect_month_journals_from_dir(month_dir: Path) -> list[dict]:
    journals_dir = get_journals_dir()
    journals = []
    for journal_file in sorted(month_dir.glob("life-index_*.md")):
        if not is_live_fragment_path(journal_file, journals_dir):
            continue
        metadata = _parse_file_frontmatter(journal_file)
        if metadata:
            journals.append(metadata)
    return journals


def _collect_year_journals_from_dir(year_dir: Path) -> list[dict]:
    journals = []
    for month_dir in sorted(year_dir.iterdir()):
        if not month_dir.is_dir() or not month_dir.name.isdigit():
            continue
        for journal_file in sorted(month_dir.glob("life-index_*.md")):
            metadata = _parse_file_frontmatter(journal_file)
            if metadata:
                journals.append(metadata)
    return journals


@dataclass(frozen=True)
class _DigestScopeFacts:
    """One admission scan's per-month digest facts, shared by both node builders.

    ``by_month`` keys are ``(YYYY, MM)`` month folders and values are the
    admitted digests living there, in the scan's stable order; a digest that is
    misplaced, duplicated, or problem-bearing is never present.
    """

    by_month: Dict[tuple[str, str], tuple[AdmittedDigest, ...]]
    topics_by_month: Dict[tuple[str, str], Counter]

    def month_digests(self, year: str, month: str) -> tuple[AdmittedDigest, ...]:
        return self.by_month.get((year, month), ())

    def month_digest_count(self, year: str, month: str) -> int:
        return len(self.month_digests(year, month))

    def year_digest_count(self, year: str) -> int:
        return sum(
            len(items) for (item_year, _month), items in self.by_month.items() if item_year == year
        )

    def topics(self, year: str, month: str) -> Counter:
        return self.topics_by_month.get((year, month), Counter())


def _collect_digest_scope_facts() -> _DigestScopeFacts:
    """Admitted day digests grouped per ``(YYYY, MM)`` month folder, with topics.

    The legacy fallback topic summaries include each digest's topic values so a
    month or year whose index page is missing still summarizes its digests'
    topics truthfully. Each digest contributes each of its topic values at most
    once.
    """
    by_month: Dict[tuple[str, str], list[AdmittedDigest]] = {}
    topics: Dict[tuple[str, str], Counter] = {}
    for admitted in scan_digest_admission().admitted:
        key = (admitted.year, admitted.month)
        by_month.setdefault(key, []).append(admitted)
        values = admitted.metadata.get("topic")
        if isinstance(values, str):
            values = [values]
        if not isinstance(values, list):
            continue
        month_counter = topics.setdefault(key, Counter())
        for value in dict.fromkeys(str(item) for item in values if item):
            month_counter.update([value])
    return _DigestScopeFacts(
        by_month={key: tuple(items) for key, items in by_month.items()},
        topics_by_month=topics,
    )


def _max_journal_mtime(scope_dir: Path) -> Optional[float]:
    max_mtime: Optional[float] = None
    for journal_file in iter_journal_files_of_kind(
        scope_dir, (JournalFileKind.FRAGMENT, JournalFileKind.DIGEST)
    ):
        try:
            mtime = journal_file.stat().st_mtime
        except OSError:
            continue
        if max_mtime is None or mtime > max_mtime:
            max_mtime = mtime
    return max_mtime


def _stored_digest_count(metadata: dict) -> Optional[int]:
    """The ``digests`` count a generated index stores, ``None`` when it stores none.

    A legacy or hand-written index carries no ``digests`` field: there is no
    stored digest state to disagree with disk, so only the mtime check applies.
    """
    if "digests" not in metadata:
        return None
    try:
        return int(metadata.get("digests") or 0)
    except (TypeError, ValueError):
        return None


def _month_signature_matches(
    month_dir: Path, metadata: dict, digests: tuple[AdmittedDigest, ...]
) -> Optional[bool]:
    """Whether a stored month ``source_signature`` still covers the month's sources.

    ``None`` when the index stores no signature (nothing to verify); otherwise
    the recomputation over the same month files and admitted digest bytes the
    generator hashes, so a digest create, rewrite, or delete is never invisible
    to freshness.
    """
    stored = metadata.get("source_signature")
    if not isinstance(stored, str) or not stored:
        return None
    current = month_source_signature(
        month_dir, [(item.path.name, item.file.raw) for item in digests]
    )
    return stored == current


def _compute_freshness(
    index_path: Path,
    scope_dir: Path,
    entry_count: int,
    *,
    digest_count: int = 0,
    stored_digest_count: Optional[int] = None,
    signature_matches: Optional[bool] = None,
) -> str:
    """Freshness of one index node.

    A scope is ``empty`` only when it holds neither entries nor admitted
    digests. A digest-only scope still has an index to compare: the stored
    ``digests`` count must agree with disk (a deleted digest makes the node
    ``stale`` instead of ``fresh``), and a stored ``source_signature`` must
    still match the month's current sources.
    """
    if entry_count == 0 and digest_count == 0:
        return "empty"
    if not index_path.exists():
        return "missing_index"
    if stored_digest_count is not None and stored_digest_count != digest_count:
        return "stale"
    if signature_matches is False:
        return "stale"
    try:
        idx_mtime = index_path.stat().st_mtime
    except OSError:
        return "missing_index"
    max_j = _max_journal_mtime(scope_dir)
    if max_j is not None and max_j > idx_mtime:
        return "stale"
    return "fresh"


def _build_root_node() -> IndexNode:
    user_data_dir = get_user_data_dir()
    journals_dir = get_journals_dir()
    index_path = user_data_dir / "INDEX.md"
    digest_facts = _collect_digest_scope_facts()
    total_digests = sum(len(items) for items in digest_facts.by_month.values())

    fm = _parse_index_frontmatter(index_path)
    if fm:
        entry_count = int(fm.get("total_entries", 0) or 0)
        date_range = str(fm.get("date_range", ""))
        has_index = True
    else:
        all_journals = []
        if journals_dir.exists():
            for year_dir in sorted(journals_dir.iterdir()):
                if year_dir.is_dir() and year_dir.name.isdigit():
                    all_journals.extend(_collect_year_journals_from_dir(year_dir))
        entry_count = len(all_journals)
        date_range = ""
        has_index = False

    freshness = _compute_freshness(
        index_path, journals_dir, entry_count, digest_count=total_digests
    )

    return IndexNode(
        node_id="root",
        level="root",
        path=index_path,
        relative_path="INDEX.md",
        year=None,
        month=None,
        entry_count=entry_count,
        topics={},
        date_range=date_range,
        has_index=has_index,
        freshness=freshness,
    )


def _build_year_nodes() -> list[IndexNode]:
    journals_dir = get_journals_dir()
    if not journals_dir.exists():
        return []

    digest_facts = _collect_digest_scope_facts()
    nodes: list[IndexNode] = []
    for year_dir in sorted(journals_dir.iterdir()):
        if not year_dir.is_dir() or not year_dir.name.isdigit():
            continue
        year = int(year_dir.name)
        index_path = year_dir / f"index_{year}.md"
        digest_count = digest_facts.year_digest_count(year_dir.name)
        stored_digest_count: Optional[int] = None

        fm = _parse_index_frontmatter(index_path)
        if fm:
            entry_count = int(fm.get("entries", 0) or 0)
            stored_digest_count = _stored_digest_count(fm)
            topics_raw = fm.get("topics", {})
            topics = (
                {str(k): int(v) for k, v in topics_raw.items()}
                if isinstance(topics_raw, dict)
                else {}
            )
            has_index = True
        else:
            journals = _collect_year_journals_from_dir(year_dir)
            topics_counter: Counter = Counter(_aggregate_counts(journals, "topic"))
            for (year_key, _month_key), month_counter in digest_facts.topics_by_month.items():
                if year_key == year_dir.name:
                    topics_counter.update(month_counter)
            entry_count = len(journals)
            topics = dict(topics_counter)
            has_index = False

        # A year holding only admitted digests is a real navigation node.
        if entry_count == 0 and digest_count == 0:
            continue

        freshness = _compute_freshness(
            index_path,
            year_dir,
            entry_count,
            digest_count=digest_count,
            stored_digest_count=stored_digest_count,
        )

        nodes.append(
            IndexNode(
                node_id=f"year:{year}",
                level="year",
                path=index_path,
                relative_path=f"Journals/{year}/index_{year}.md",
                year=year,
                month=None,
                entry_count=entry_count,
                topics=topics,
                date_range="",
                has_index=has_index,
                freshness=freshness,
            )
        )
    return nodes


def _build_month_nodes() -> list[IndexNode]:
    journals_dir = get_journals_dir()
    if not journals_dir.exists():
        return []

    digest_facts = _collect_digest_scope_facts()
    nodes: list[IndexNode] = []
    for year_dir in sorted(journals_dir.iterdir()):
        if not year_dir.is_dir() or not year_dir.name.isdigit():
            continue
        year = int(year_dir.name)
        for month_dir in sorted(year_dir.iterdir()):
            if not month_dir.is_dir() or not month_dir.name.isdigit():
                continue
            month = int(month_dir.name)
            index_path = month_dir / f"index_{year}-{month:02d}.md"
            month_digests = digest_facts.month_digests(year_dir.name, month_dir.name)
            digest_count = len(month_digests)
            stored_digest_count: Optional[int] = None
            signature_matches: Optional[bool] = None

            fm = _parse_index_frontmatter(index_path)
            if fm:
                entry_count = int(fm.get("entries", 0) or 0)
                stored_digest_count = _stored_digest_count(fm)
                signature_matches = _month_signature_matches(month_dir, fm, month_digests)
                topics_raw = fm.get("topics", {})
                topics = (
                    {str(k): int(v) for k, v in topics_raw.items()}
                    if isinstance(topics_raw, dict)
                    else {}
                )
                date_range = str(fm.get("date_range", ""))
                has_index = True
            else:
                journals = _collect_month_journals_from_dir(month_dir)
                topics_counter: Counter = Counter(_aggregate_counts(journals, "topic"))
                topics_counter.update(digest_facts.topics(year_dir.name, month_dir.name))
                entry_count = len(journals)
                topics = dict(topics_counter)
                date_range = f"{year}-{month:02d}"
                has_index = False

            # A month holding only admitted digests is a real navigation node.
            if entry_count == 0 and digest_count == 0:
                continue

            freshness = _compute_freshness(
                index_path,
                month_dir,
                entry_count,
                digest_count=digest_count,
                stored_digest_count=stored_digest_count,
                signature_matches=signature_matches,
            )

            nodes.append(
                IndexNode(
                    node_id=f"month:{year}-{month:02d}",
                    level="month",
                    path=index_path,
                    relative_path=f"Journals/{year}/{month:02d}/index_{year}-{month:02d}.md",
                    year=year,
                    month=month,
                    entry_count=entry_count,
                    topics=topics,
                    date_range=date_range,
                    has_index=has_index,
                    freshness=freshness,
                )
            )
    return nodes


def enumerate_index_nodes(level: str = "all") -> list[IndexNode]:
    if level not in _VALID_LEVELS:
        raise ValueError(f"level must be one of {sorted(_VALID_LEVELS)}, got '{level}'")

    if level == "root":
        return [_build_root_node()]
    if level == "year":
        return _build_year_nodes()
    if level == "month":
        return _build_month_nodes()
    nodes = [_build_root_node()]
    nodes.extend(_build_year_nodes())
    nodes.extend(_build_month_nodes())
    return nodes


def check_index_tree_freshness(level: str = "all") -> dict:
    nodes = enumerate_index_nodes(level=level)
    issues: list[dict] = []
    for node in nodes:
        if node.freshness in ("stale", "missing_index"):
            issues.append(
                {
                    "node_id": node.node_id,
                    "level": node.level,
                    "freshness": node.freshness,
                    "relative_path": node.relative_path,
                }
            )
    all_empty = all(n.freshness == "empty" for n in nodes)
    if all_empty:
        return {"status": "empty_tree", "total_nodes": len(nodes), "issues": issues}
    return {
        "status": "all_fresh" if not issues else "has_issues",
        "total_nodes": len(nodes),
        "issues": issues,
    }


def index_node_ref_for_date(date_str: str) -> Optional[Dict[str, str]]:
    if not date_str or len(date_str) < 7:
        return None
    try:
        year = date_str[:4]
        month = date_str[5:7]
        return build_month_node_ref(year, month)
    except (ValueError, IndexError):
        return None


def index_node_refs_for_range(
    since: Optional[str | datetime.date],
    until: Optional[str | datetime.date],
) -> list[Dict[str, str]]:
    if since is None or until is None:
        return []
    try:
        if isinstance(since, datetime.date):
            start = since
        else:
            start = datetime.date.fromisoformat(since)
        if isinstance(until, datetime.date):
            end = until
        else:
            end = datetime.date.fromisoformat(until)
    except (ValueError, TypeError):
        return []
    if end < start:
        return []
    refs: list[Dict[str, str]] = []
    cursor_year = start.year
    cursor_month = start.month
    while (cursor_year, cursor_month) <= (end.year, end.month):
        ref = build_month_node_ref(f"{cursor_year:04d}", f"{cursor_month:02d}")
        if ref is not None:
            refs.append(ref)
        cursor_month += 1
        if cursor_month > 12:
            cursor_month = 1
            cursor_year += 1
    return refs
