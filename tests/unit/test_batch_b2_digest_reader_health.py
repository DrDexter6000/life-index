"""Batch B2: ``digest list``, ``backlinked_by_items``, the get/batch-get
``display_label`` and the damaged search index (``health`` / ``index``).

Every run uses a ``tmp_path`` sandbox (``isolated_data_dir``); CLI contracts are
checked through real ``python -m tools`` subprocesses.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.unit.digest_test_support import (
    fragment_content,
    rel_path,
    write_fragment,
    write_payload,
)
from tools.digest.list_digests import list_digests
from tools.digest.prepare import prepare_day
from tools.digest.write import write_digest
from tools.lib import search_index
from tools.lib.errors import ErrorCode
from tools.lib.file_lock import FileLock, get_index_lock_path
from tools.lib.metadata_cache import (
    init_metadata_cache,
    query_backlinked_by_items_readonly,
    query_backlinked_by_readonly,
)
from tools.lib.paths import get_metadata_db_path

REPO_ROOT = Path(__file__).resolve().parents[2]
ITEM_KEYS = {"rel_path", "display_label", "date", "entry_kind"}
LIST_ITEM_KEYS = {"digest_id", "rel_path", "date", "display_label", "excerpt", "abstract"}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _run(data_dir: Path, argv: list[str]) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["LIFE_INDEX_DATA_DIR"] = str(data_dir)
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, *argv],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=180,
        check=False,
    )


def _cli(data_dir: Path, *args: str) -> tuple[int, dict[str, Any]]:
    result = _run(data_dir, ["-m", "tools", *args])
    assert result.stdout.strip(), f"no JSON on stdout; stderr: {result.stderr}"
    return result.returncode, json.loads(result.stdout)


def _cli_ok(data_dir: Path, *args: str) -> dict[str, Any]:
    code, payload = _cli(data_dir, *args)
    assert code == 0, payload
    assert payload["success"] is True, payload
    return payload


def _snapshot(root: Path) -> dict[str, bytes | None]:
    """Every path under ``root`` with its bytes (``None`` for a directory)."""
    return {
        path.relative_to(root).as_posix(): path.read_bytes() if path.is_file() else None
        for path in root.rglob("*")
    }


def _journal(
    data_dir: Path,
    day: str,
    *,
    seq: int = 1,
    title: str | None = None,
    body: str = "Body text.",
    related: tuple[str, ...] = (),
    date: str | None = None,
) -> str:
    """One structured journal; returns its rel_path."""
    lines = ["---"]
    if title is not None:
        lines.append(f"title: {title}")
    lines.append(f"date: {date or day}")
    if related:
        lines.append(f"related_entries: {json.dumps(list(related))}")
    lines += ["---", "", body, ""]
    path = write_fragment(data_dir, wall_day=day, seq=seq, content="\n".join(lines))
    return rel_path(data_dir, path)


def _raw_fragment(data_dir: Path, day: str, text: str, *, related: tuple[str, ...] = ()) -> str:
    """One new-form (``kind: fragment``) entry; returns its rel_path."""
    content = fragment_content(
        fragment_id=f"{int(day.replace('-', '')):032x}", wall=f"{day}T09:15:00", text=text
    )
    if related:
        content = content.replace(
            "schema_version: 3\n",
            f"schema_version: 3\nrelated_entries: {json.dumps(list(related))}\n",
        )
    return rel_path(data_dir, write_fragment(data_dir, wall_day=day, seq=1, content=content))


def _digest(data_dir: Path, day: str, *, body: str | None = None, **fields: Any) -> dict[str, Any]:
    """Publish one day digest over a fresh fragment of that day."""
    _raw_fragment(data_dir, day, f"Something happened on {day}.")
    payload = write_payload(prepare_day(day), body or f"## Heading\n\nThe day {day}. More text.\n")
    payload.update(fields)
    written = write_digest(payload)
    assert written["success"] is True, written
    return written


def _digest_rel(day: str) -> str:
    return f"Journals/{day[:4]}/{day[5:7]}/digest_{day}.md"


# ---------------------------------------------------------------------------
# 1. digest list
# ---------------------------------------------------------------------------


@pytest.fixture
def three_digests(isolated_data_dir: Path) -> Path:
    _digest(isolated_data_dir, "2026-03-05")
    _digest(isolated_data_dir, "2026-04-02", title="April title", abstract="April abstract.")
    _digest(isolated_data_dir, "2026-03-01")
    return isolated_data_dir


class TestDigestList:
    def test_newest_first_with_the_compact_item_shape(self, three_digests: Path):
        listed = list_digests()

        assert listed["success"] is True, listed
        assert listed["command"] == "digest list"
        assert (listed["total"], listed["limit"], listed["offset"]) == (3, 20, 0)
        assert listed["has_more"] is False
        assert [item["date"] for item in listed["items"]] == [
            "2026-04-02",
            "2026-03-05",
            "2026-03-01",
        ]
        assert all(set(item) == LIST_ITEM_KEYS for item in listed["items"])
        assert listed["scan"] == {"complete": True, "skipped": [], "unreadable_paths": []}

        titled, untitled = listed["items"][0], listed["items"][1]
        assert titled["rel_path"] == _digest_rel("2026-04-02")
        assert len(titled["digest_id"]) == 32
        assert titled["display_label"] == "April title"
        assert titled["abstract"] == titled["excerpt"] == "April abstract."
        # No title / abstract: the label and the preview come from the body.
        assert untitled["display_label"] == "Heading"
        assert untitled["excerpt"] == "The day 2026-03-05. More text."
        assert untitled["abstract"] == ""

    def test_long_excerpt_is_truncated(self, isolated_data_dir: Path):
        _digest(isolated_data_dir, "2026-03-01", body="> " + "字" * 400 + "\n")

        [item] = list_digests()["items"]

        assert item["excerpt"] == "字" * 160 + "…"

    @pytest.mark.parametrize(
        ("limit", "offset", "dates", "has_more"),
        [
            (2, 0, ["2026-04-02", "2026-03-05"], True),
            (2, 2, ["2026-03-01"], False),
            (1, 1, ["2026-03-05"], True),
            (200, 10, [], False),
        ],
    )
    def test_pagination(
        self, three_digests: Path, limit: int, offset: int, dates: list[str], has_more: bool
    ):
        listed = list_digests(limit=limit, offset=offset)

        assert [item["date"] for item in listed["items"]] == dates
        assert listed["total"] == 3
        assert listed["has_more"] is has_more

    @pytest.mark.parametrize(
        ("date_from", "date_to", "dates"),
        [
            ("2026-03-05", None, ["2026-04-02", "2026-03-05"]),
            (None, "2026-03-05", ["2026-03-05", "2026-03-01"]),
            ("2026-03-05", "2026-03-05", ["2026-03-05"]),
            ("2027-01-01", None, []),
        ],
    )
    def test_inclusive_date_range(
        self, three_digests: Path, date_from: str, date_to: str, dates: list[str]
    ):
        listed = list_digests(date_from=date_from, date_to=date_to)

        assert [item["date"] for item in listed["items"]] == dates
        assert listed["total"] == len(dates)

    def test_cli_filters_then_pages(self, three_digests: Path):
        listed = _cli_ok(
            three_digests,
            "digest",
            "list",
            "--date-from",
            "2026-03-01",
            "--date-to",
            "2026-03-31",
            "--limit",
            "1",
            "--offset",
            "1",
            "--json",
        )

        assert [item["date"] for item in listed["items"]] == ["2026-03-01"]
        assert (listed["total"], listed["has_more"]) == (2, False)

    @pytest.mark.parametrize(
        "args",
        [
            ("--limit", "0"),
            ("--limit", "201"),
            ("--offset", "-1"),
            ("--date-from", "2026-02-30"),
            ("--date-to", "20260301"),
            ("--date-from", "2026-03-02", "--date-to", "2026-03-01"),
        ],
    )
    def test_cli_refuses_bad_arguments(self, isolated_data_dir: Path, args: tuple[str, ...]):
        code, payload = _cli(isolated_data_dir, "digest", "list", *args)

        assert code == 1
        assert payload["success"] is False
        assert payload["error"]["code"] == ErrorCode.INVALID_INPUT

    def test_missing_data_directory_stays_missing(self, tmp_path: Path):
        data_dir = tmp_path / "never-created"

        listed = _cli_ok(data_dir, "digest", "list")

        assert listed["items"] == []
        assert (listed["total"], listed["has_more"]) == (0, False)
        assert not data_dir.exists()

    def test_listing_writes_nothing_and_builds_no_database(self, three_digests: Path):
        shutil.rmtree(three_digests / ".cache", ignore_errors=True)
        before = _snapshot(three_digests)

        listed = _cli_ok(three_digests, "digest", "list")

        assert listed["total"] == 3
        assert _snapshot(three_digests) == before

    def test_an_invalid_digest_is_reported_not_listed(self, isolated_data_dir: Path):
        broken = isolated_data_dir / _digest_rel("2026-03-01")
        broken.parent.mkdir(parents=True, exist_ok=True)
        broken.write_text("---\nkind: digest\n---\n\nhalf a digest\n", encoding="utf-8")

        listed = list_digests()

        assert listed["items"] == []
        assert listed["scan"]["skipped"] == [
            {"path": _digest_rel("2026-03-01"), "reason": "invalid_digest"}
        ]


# ---------------------------------------------------------------------------
# 2. backlinked_by_items
# ---------------------------------------------------------------------------

TARGET_DAY = "2026-03-10"
LINKED_DIGEST_DAY = "2026-03-08"
SOURCE_DIGEST_DAY = "2026-03-07"


@pytest.fixture
def linked(isolated_data_dir: Path) -> dict[str, Any]:
    """One journal and one digest, each linked by four kinds of source."""
    data_dir = isolated_data_dir
    target = _journal(data_dir, TARGET_DAY, title="Target")
    _digest(data_dir, LINKED_DIGEST_DAY)
    linked_digest = _digest_rel(LINKED_DIGEST_DAY)
    both = (target, linked_digest)
    _digest(data_dir, SOURCE_DIGEST_DAY, related_entries=list(both))
    structured = _journal(
        data_dir, "2026-03-11", title="Structured source", related=both, date="2026-03-20"
    )
    fragment = _raw_fragment(data_dir, "2026-03-12", "The sea was loud! Still.", related=both)
    uncached = _journal(data_dir, "2026-03-13", title="Never cached", related=both)

    _cli_ok(data_dir, "index", "--json")
    conn = sqlite3.connect(get_metadata_db_path())
    try:
        deleted = conn.execute(
            "DELETE FROM metadata_cache WHERE file_path LIKE ?", ("%" + uncached.split("/")[-1],)
        ).rowcount
        conn.commit()
    finally:
        conn.close()
    assert deleted == 1

    expected = [
        {
            "rel_path": _digest_rel(SOURCE_DIGEST_DAY),
            "display_label": None,
            "date": SOURCE_DIGEST_DAY,
            "entry_kind": "digest",
        },
        {
            "rel_path": structured,
            "display_label": "Structured source",
            "date": "2026-03-20",
            "entry_kind": "journal",
        },
        {
            "rel_path": fragment,
            "display_label": "The sea was loud!",
            "date": "2026-03-12",
            "entry_kind": "fragment",
        },
        {
            "rel_path": uncached,
            "display_label": None,
            "date": "2026-03-13",
            "entry_kind": "journal",
        },
    ]
    return {
        "data_dir": data_dir,
        "target": target,
        "structured": structured,
        "expected": expected,
    }


def _cached_paths() -> list[str]:
    conn = sqlite3.connect(get_metadata_db_path())
    try:
        return [row[0] for row in conn.execute("SELECT file_path FROM metadata_cache")]
    finally:
        conn.close()


def _rows_for(name_suffix: str) -> list[str]:
    return [path for path in _cached_paths() if path.endswith(name_suffix)]


def _respell_row(old: str, new: str, label: str) -> None:
    conn = sqlite3.connect(get_metadata_db_path())
    try:
        conn.execute(
            "UPDATE metadata_cache SET file_path = ?, display_label = ? WHERE file_path = ?",
            (new, label, old),
        )
        conn.commit()
    finally:
        conn.close()


class TestBacklinkedByItems:
    def test_journal_get_and_digest_show_describe_every_source_in_order(self, linked):
        data_dir = linked["data_dir"]
        got = _cli_ok(data_dir, "journal", "get", "--path", linked["target"])["data"]
        shown = _cli_ok(data_dir, "digest", "show", "--date", LINKED_DIGEST_DAY)

        for response in (got, shown):
            items = response["backlinked_by_items"]
            assert response["relation_index_status"] == "ok"
            assert all(set(item) == ITEM_KEYS for item in items)
            assert items == linked["expected"]
            assert response["backlinked_by"] == [item["rel_path"] for item in items]
        # A digest source is never cached, before or after being read.
        assert not [p for p in _cached_paths() if Path(p).name.startswith("digest_")]

    def test_batch_get_never_carries_the_items(self, linked):
        data_dir = linked["data_dir"]

        batch = _cli_ok(
            data_dir,
            "journal",
            "batch-get",
            "--path",
            linked["target"],
            "--path",
            linked["structured"],
        )["data"]["items"]

        assert all("backlinked_by_items" not in item for item in batch)
        assert batch[0]["backlinked_by"] == [item["rel_path"] for item in linked["expected"]]

    def test_no_backlinks_is_an_empty_list(self, linked):
        data_dir = linked["data_dir"]

        got = _cli_ok(data_dir, "journal", "get", "--path", linked["structured"])["data"]

        assert got["backlinked_by"] == []
        assert got["backlinked_by_items"] == []

    @pytest.mark.parametrize(
        "respell",
        [
            lambda path: path.upper(),
            lambda path: path.replace("/", "\\"),
            lambda path: "/old/data/dir/" + path[path.index("Journals/") :],
        ],
        ids=["case", "backslashes", "moved-data-dir"],
    )
    def test_cache_row_is_found_under_another_spelling(self, linked, respell):
        [row] = _rows_for(linked["structured"])
        _respell_row(row, respell(row), "Respelled row")

        items, status = query_backlinked_by_items_readonly([linked["target"]])

        assert status == "ok"
        labels = {item["rel_path"]: item["display_label"] for item in items[linked["target"]]}
        assert labels[linked["structured"]] == "Respelled row"

    def test_disagreeing_foreign_rows_are_not_guessed(self, linked):
        structured = linked["structured"]
        [row] = _rows_for(structured)
        _respell_row(row, f"/old/a/{structured}", "From a")
        conn = sqlite3.connect(get_metadata_db_path())
        try:
            conn.execute(
                "INSERT INTO metadata_cache (file_path, display_label) VALUES (?, 'From b')",
                (f"/old/b/{structured}",),
            )
            conn.commit()
        finally:
            conn.close()

        items, _status = query_backlinked_by_items_readonly([linked["target"]])

        [entry] = [item for item in items[linked["target"]] if item["rel_path"] == structured]
        assert entry["display_label"] is None
        assert entry["date"] == "2026-03-11"

    def test_unreadable_cache_table_keeps_every_source(self, linked):
        conn = sqlite3.connect(get_metadata_db_path())
        try:
            conn.execute("DROP TABLE metadata_cache")
            conn.commit()
        finally:
            conn.close()

        items, status = query_backlinked_by_items_readonly([linked["target"]])
        backlinks, plain_status = query_backlinked_by_readonly([linked["target"]])

        assert status == plain_status == "ok"
        entries = items[linked["target"]]
        assert [item["rel_path"] for item in entries] == backlinks[linked["target"]]
        assert all(item["display_label"] is None for item in entries)

    def test_missing_index_is_null_and_builds_nothing(self, isolated_data_dir: Path):
        target = _journal(isolated_data_dir, TARGET_DAY, title="Target")
        _digest(isolated_data_dir, LINKED_DIGEST_DAY)
        shutil.rmtree(isolated_data_dir / ".cache", ignore_errors=True)

        got = _cli_ok(isolated_data_dir, "journal", "get", "--path", target)["data"]
        shown = _cli_ok(isolated_data_dir, "digest", "show", "--date", LINKED_DIGEST_DAY)

        for response in (got, shown):
            assert response["backlinked_by"] is None
            assert response["backlinked_by_items"] is None
            assert response["relation_index_status"] == "missing"
        assert not (isolated_data_dir / ".cache").exists()

    def test_status_matches_the_plain_query(self, isolated_data_dir: Path):
        db_path = get_metadata_db_path()
        db_path.unlink(missing_ok=True)
        assert query_backlinked_by_items_readonly(["a"]) == (None, "missing")

        db_path.parent.mkdir(parents=True, exist_ok=True)
        db_path.write_bytes(b"this is not a sqlite database")
        assert query_backlinked_by_items_readonly(["a"]) == (None, "unavailable")
        assert query_backlinked_by_readonly(["a"]) == (None, "unavailable")

        db_path.unlink()
        init_metadata_cache().close()
        assert query_backlinked_by_items_readonly(["a"]) == ({"a": []}, "ok")


# ---------------------------------------------------------------------------
# 3. display_label on get / batch-get
# ---------------------------------------------------------------------------


class TestJournalDisplayLabel:
    def test_get_batch_get_and_list_agree(self, isolated_data_dir: Path):
        data_dir = isolated_data_dir
        titled = _journal(data_dir, "2026-03-03", title="A title", body="# A title\n\nWords.")
        untitled = _raw_fragment(data_dir, "2026-03-02", "Rain all day。 Then sun.")
        odd = _journal(data_dir, "2026-03-01", title="[one, two]")

        listed = _cli_ok(data_dir, "journal", "list", "--recent")["data"]["items"]
        labels = {item["rel_path"]: item["display_label"] for item in listed}
        assert labels[titled] == "A title"
        assert labels[untitled] == "Rain all day。"

        batch = _cli_ok(
            data_dir,
            "journal",
            "batch-get",
            "--path",
            titled,
            "--path",
            untitled,
            "--path",
            odd,
        )["data"]["items"]
        singles = [
            _cli_ok(data_dir, "journal", "get", "--path", path)["data"]
            for path in (titled, untitled, odd)
        ]

        for item in [*batch, *singles]:
            assert item["display_label"] == labels[item["rel_path"]]
            assert "body_without_leading_h1" not in item
            assert "leading_h1_matches_title" not in item
        # The original text is served untouched, leading heading included.
        assert singles[0]["content"].startswith("# A title")


# ---------------------------------------------------------------------------
# 4. A damaged search index: health, index and the lock timeout
# ---------------------------------------------------------------------------


def _fts_db(data_dir: Path) -> Path:
    return data_dir / ".index" / "journals_fts.db"


def _drop_sidecars(db: Path) -> None:
    for suffix in ("-wal", "-shm"):
        db.with_name(db.name + suffix).unlink(missing_ok=True)


def _garbage(db: Path) -> None:
    _drop_sidecars(db)
    db.write_bytes(os.urandom(8192))


def _damaged_pages(db: Path) -> None:
    """A readable header and schema page; every later page overwritten."""
    _drop_sidecars(db)
    raw = db.read_bytes()
    page = int.from_bytes(raw[16:18], "big")
    assert len(raw) > page
    db.write_bytes(raw[:page] + b"\xab" * (len(raw) - page))


def _no_journals_table(db: Path) -> None:
    _drop_sidecars(db)
    db.unlink()
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE unrelated (x)")
    conn.commit()
    conn.close()


def _search_check(data_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    payload = _cli_ok(data_dir, "health", "--json")
    [check] = [c for c in payload["data"]["checks"] if c["name"] == "search_index"]
    return check, payload["data"]


class TestDamagedSearchIndex:
    @pytest.mark.parametrize(
        "damage",
        [_garbage, _damaged_pages, _no_journals_table],
        ids=["garbage", "damaged-pages", "no-journals-table"],
    )
    def test_health_reports_it_and_rebuild_repairs_it(self, isolated_data_dir: Path, damage):
        data_dir = isolated_data_dir
        entry = _journal(data_dir, "2026-03-01", title="Lighthouse", body="lighthouse walk")
        _cli_ok(data_dir, "index", "--json")
        damage(_fts_db(data_dir))
        before = _snapshot(data_dir)

        check, data = _search_check(data_dir)

        assert check["status"] == "warning"
        assert check["fts_index_healthy"] is False
        assert check["error"]
        assert check["suggested_command"] == "life-index index --rebuild"
        assert check["side_effect"] == "write"
        assert check["issue"] in data["issues"]
        assert _snapshot(data_dir) == before

        rebuilt = _cli_ok(data_dir, "index", "--rebuild", "--json")
        assert rebuilt["fts"]["success"] is True

        check, _data = _search_check(data_dir)
        assert check["status"] == "ok"
        assert check["fts_index_healthy"] is True
        conn = sqlite3.connect(_fts_db(data_dir))
        try:
            assert [row[0] for row in conn.execute("SELECT path FROM journals")] == [entry]
        finally:
            conn.close()

    def test_healthy_probe_creates_no_files(self, isolated_data_dir: Path):
        from tools.health import _check_index

        _journal(isolated_data_dir, "2026-03-01")
        _cli_ok(isolated_data_dir, "index", "--json")
        _drop_sidecars(_fts_db(isolated_data_dir))
        before = _snapshot(isolated_data_dir)

        check, issue = _check_index()

        assert (check["status"], check["fts_index_healthy"], issue) == ("ok", True, "")
        assert _snapshot(isolated_data_dir) == before

    def test_probe_opens_paths_with_uri_metacharacters(self, tmp_path: Path):
        from tools.health import _probe_fts_index

        db = tmp_path / "data #100%" / "journals_fts.db"
        db.parent.mkdir()
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE journals (path)")
        conn.commit()
        conn.close()

        assert _probe_fts_index(db) == ""

    def test_probe_reads_content_still_in_the_wal(self, isolated_data_dir: Path):
        from tools.health import _check_index

        writer = search_index.init_fts_db()
        try:
            db = _fts_db(isolated_data_dir)
            assert db.with_name(db.name + "-wal").stat().st_size > 0

            check, _issue = _check_index()

            assert check["fts_index_healthy"] is True, check
        finally:
            writer.close()

    def test_forced_recreate_keeps_a_healthy_database_file(self, isolated_data_dir: Path):
        conn = search_index.init_fts_db()
        conn.execute("CREATE TABLE survivor (x)")
        conn.commit()
        conn.close()

        conn = search_index.init_fts_db(force_recreate=True)
        try:
            assert conn.execute("SELECT COUNT(*) FROM survivor").fetchone() == (0,)
        finally:
            conn.close()

    def test_a_busy_database_is_not_damage(self, isolated_data_dir: Path, monkeypatch):
        def busy(*_args: Any, **_kwargs: Any) -> None:
            raise sqlite3.OperationalError("database is locked")

        monkeypatch.setattr(search_index.sqlite3, "connect", busy)

        assert search_index._fts_db_is_damaged(_fts_db(isolated_data_dir)) is False

    @pytest.mark.parametrize("flags", [["--json"], ["--explain"], []], ids=["json", "explain", ""])
    def test_index_lock_timeout_is_a_structured_failure(
        self, isolated_data_dir: Path, flags: list[str]
    ):
        # The real CLI entry point, with only the rebuild lock wait shortened.
        script = (
            "import sys, tools.build_index as build\n"
            "build.FILE_LOCK_TIMEOUT_REBUILD = 0.3\n"
            "from tools.build_index.__main__ import main\n"
            f"sys.argv = ['life-index index', '--rebuild', *{flags!r}]\n"
            "main()\n"
        )
        with FileLock(get_index_lock_path(), timeout=5):
            result = _run(isolated_data_dir, ["-c", script])

        assert result.returncode == 1, result.stderr
        payload = json.loads(result.stdout)
        assert payload["success"] is False
        assert payload["error"]["code"] == ErrorCode.LOCK_TIMEOUT
