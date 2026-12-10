"""Tests for the one-pass journal fragment stat scan (tools/lib/journal_files.py)."""

from __future__ import annotations

import os
import time
from pathlib import Path

from tools.lib.journal_files import JournalFileScan, iter_journal_files, scan_journal_files


def _write(path: Path, body: str = "body") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\ntitle: {path.stem}\ndate: 2026-03-07\n---\n{body}", encoding="utf-8")
    return path


class _FakeEntry:
    """A scandir entry whose stat can be made to fail."""

    def __init__(self, path: Path, *, is_dir: bool = False, stat_error: bool = False) -> None:
        self.path = str(path)
        self.name = path.name
        self._is_dir = is_dir
        self._stat_error = stat_error

    def is_dir(self) -> bool:
        return self._is_dir

    def is_file(self) -> bool:
        return not self._is_dir

    def stat(self):
        if self._stat_error:
            raise OSError("stat failed")
        return os.stat(self.path)


class _FakeScandir:
    def __init__(self, entries: list[_FakeEntry]) -> None:
        self._entries = entries

    def __enter__(self):
        return iter(self._entries)

    def __exit__(self, *_exc) -> bool:
        return False


class TestFragmentStatScan:
    def test_returns_path_mtime_and_size_for_every_fragment(self, tmp_path: Path):
        journals = tmp_path / "Journals"
        created = [
            _write(journals / "2026" / "03" / "life-index_2026-03-07_001.md"),
            _write(journals / "2026" / "03" / "life-index_2026-03-08_002.md"),
            _write(journals / "2025" / "12" / "life-index_2025-12-31_001.md"),
        ]
        # Give each file a distinguishable mtime/size.
        for index, path in enumerate(created):
            stamp = 1_700_000_000.25 + index
            os.utime(path, (stamp, stamp))

        scan = scan_journal_files(journals)

        assert [item.path for item in scan.stats] == list(iter_journal_files(journals))
        for item in scan.stats:
            stat = item.path.stat()
            assert item.mtime == stat.st_mtime
            assert item.size == stat.st_size
        assert scan.unreadable_paths == ()

    def test_mtime_equals_path_stat_mtime_for_every_file(self, tmp_path: Path):
        journals = tmp_path / "Journals"
        paths = []
        for day in range(1, 16):
            paths.append(
                _write(
                    journals / "2026" / "03" / f"life-index_2026-03-{day:02d}_{day:03d}.md",
                    body="x" * day,
                )
            )
        # Include a pre-1970-style/fractional stamp to exercise float conversion.
        for index, path in enumerate(paths):
            stamp = time.time() - index * 12345.678
            os.utime(path, (stamp, stamp))

        scan = scan_journal_files(journals)

        assert len(scan.stats) == len(paths)
        for item in scan.stats:
            assert item.mtime == item.path.stat().st_mtime, item.path
            assert item.size == item.path.stat().st_size, item.path

    def test_uses_the_same_kind_and_dot_directory_rules(self, tmp_path: Path):
        journals = tmp_path / "Journals"
        month = journals / "2026" / "03"
        fragment = _write(month / "life-index_2026-03-07_001.md")
        _write(month / "index_2026-03.md")
        _write(month / "monthly_report_2026-03.md")
        _write(month / "digest_2026-03-07.md")
        _write(month / "notes.md")
        _write(month / ".revisions" / "life-index_2026-03-07_001_20260308_101500_000000.md")

        assert [item.path for item in scan_journal_files(journals).stats] == [fragment]

    def test_is_stable_and_sorted_across_calls(self, tmp_path: Path):
        journals = tmp_path / "Journals"
        for seq in (1, 2, 3):
            _write(journals / "2025" / "12" / f"life-index_2025-12-31_{seq:03d}.md")
            _write(journals / "2026" / "03" / f"life-index_2026-03-07_{seq:03d}.md")

        first = scan_journal_files(journals).stats
        second = scan_journal_files(journals).stats

        assert [item.path for item in first] == [item.path for item in second]
        assert [item.path for item in first] == sorted(item.path for item in first)
        assert first[0].path.name.startswith("life-index_2025-12-31")
        assert first[-1].path.name.startswith("life-index_2026-03-07")

    def test_missing_directory_yields_nothing(self, tmp_path: Path):
        scan = scan_journal_files(tmp_path / "does-not-exist")

        assert scan.stats == ()
        assert scan.unreadable_paths == ()
        assert scan == JournalFileScan()

    def test_walks_each_directory_once(self, tmp_path: Path, monkeypatch):
        journals = tmp_path / "Journals"
        _write(journals / "2025" / "12" / "life-index_2025-12-31_001.md")
        _write(journals / "2026" / "03" / "life-index_2026-03-07_001.md")
        _write(journals / "2026" / "04" / "life-index_2026-04-07_001.md")

        import tools.lib.journal_files as journal_files

        calls: list[str] = []
        original = journal_files.os.scandir

        def counting_scandir(path="."):
            calls.append(str(path))
            return original(path)

        monkeypatch.setattr(journal_files.os, "scandir", counting_scandir)
        scan_journal_files(journals)

        journals_abs = os.path.normcase(os.path.abspath(journals))
        under = [
            call
            for call in calls
            if os.path.normcase(os.path.abspath(call)) == journals_abs
            or os.path.normcase(os.path.abspath(call)).startswith(journals_abs + os.sep)
        ]
        # root + 2 year dirs + 3 month dirs, each visited exactly once.
        assert len(under) == 6
        assert len(set(under)) == 6


class TestUnreadablePaths:
    def test_a_file_whose_stat_fails_is_reported_not_dropped(self, tmp_path: Path, monkeypatch):
        import tools.lib.journal_files as journal_files

        journals = tmp_path / "Journals"
        empty_year = journals / "2025"
        empty_year.mkdir(parents=True)
        failing = journals / "2026" / "03" / "life-index_2026-03-07_001.md"
        failing.parent.mkdir(parents=True)

        roots = [
            _FakeEntry(empty_year, is_dir=True),
            _FakeEntry(failing, stat_error=True),
        ]
        original = journal_files.os.scandir

        def fake_scandir(path="."):
            if Path(path) == journals:
                return _FakeScandir(roots)
            return original(path)

        monkeypatch.setattr(journal_files.os, "scandir", fake_scandir)

        scan = scan_journal_files(journals)

        assert scan.stats == ()
        assert scan.unreadable_paths == (failing,)
        assert scan.is_unreadable(failing) is True
        assert scan.is_unreadable(failing.parent) is False
        assert scan.is_unreadable(journals / "2026" / "04" / "other.md") is False

    def test_a_directory_that_cannot_be_listed_is_reported(self, tmp_path: Path, monkeypatch):
        import tools.lib.journal_files as journal_files

        journals = tmp_path / "Journals"
        month = journals / "2026" / "03"
        _write(month / "life-index_2026-03-07_001.md")
        blocked = journals / "2026" / "04"
        blocked.mkdir(parents=True)

        original = journal_files.os.scandir

        def fake_scandir(path="."):
            if Path(path) == blocked:
                raise OSError("listing failed")
            return original(path)

        monkeypatch.setattr(journal_files.os, "scandir", fake_scandir)

        scan = scan_journal_files(journals)

        assert [item.path.name for item in scan.stats] == ["life-index_2026-03-07_001.md"]
        assert scan.unreadable_paths == (blocked,)
        assert scan.is_unreadable(blocked / "life-index_2026-04-07_001.md") is True
