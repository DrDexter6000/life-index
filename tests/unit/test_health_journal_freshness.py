"""data_directory freshness: canonical calendar-date semantics.

``health``'s ``last_journal_date`` / ``days_since_last_journal`` share the one
``tools.lib.journal_files`` freshness rule with ``no_journal_streak``: only
calendar-valid canonical fragment filenames count, mtime is irrelevant.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from tools.health import _check_data_dir


def _make_archive(tmp_path: Path, filenames: list[str]) -> tuple[Path, Path]:
    data_dir = tmp_path / "data"
    journals_dir = data_dir / "Journals"
    for name in filenames:
        path = journals_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("---\ntitle: t\n---\n", encoding="utf-8")
    return data_dir, journals_dir


def _fragment_path(date_text: str, sequence: int = 1) -> str:
    """Canonical fragment rel path under Journals/ for a filename date."""
    return f"{date_text[:4]}/{date_text[5:7]}/life-index_{date_text}_{sequence:03d}.md"


class TestDataDirectoryJournalFreshness:
    def test_empty_archive_reports_null_dates(self, tmp_path):
        data_dir, journals_dir = _make_archive(tmp_path, [])

        check, _issue = _check_data_dir(data_dir=data_dir, journals_dir=journals_dir)

        assert check["last_journal_date"] is None
        assert check["days_since_last_journal"] is None

    def test_missing_journals_dir_reports_null_dates(self, tmp_path):
        data_dir = tmp_path / "data"
        journals_dir = data_dir / "Journals"  # never created

        check, _issue = _check_data_dir(data_dir=data_dir, journals_dir=journals_dir)

        assert check["last_journal_date"] is None
        assert check["days_since_last_journal"] is None

    def test_digest_only_archive_reports_null_dates(self, tmp_path):
        data_dir, journals_dir = _make_archive(tmp_path, ["digest_2026-01-01.md"])

        check, _issue = _check_data_dir(data_dir=data_dir, journals_dir=journals_dir)

        assert check["journal_count"] == 0
        assert check["last_journal_date"] is None
        assert check["days_since_last_journal"] is None

    def test_today_journal_reports_zero_days(self, tmp_path):
        today = date.today().isoformat()
        data_dir, journals_dir = _make_archive(
            tmp_path, [_fragment_path("2026-01-01"), _fragment_path(today, sequence=2)]
        )

        check, _issue = _check_data_dir(data_dir=data_dir, journals_dir=journals_dir)

        assert check["last_journal_date"] == today
        assert check["days_since_last_journal"] == 0

    def test_future_journal_clamps_to_zero_days(self, tmp_path):
        future = (date.today() + timedelta(days=3)).isoformat()
        data_dir, journals_dir = _make_archive(
            tmp_path, [_fragment_path("2026-01-01"), _fragment_path(future)]
        )

        check, _issue = _check_data_dir(data_dir=data_dir, journals_dir=journals_dir)

        assert check["last_journal_date"] == future
        assert check["days_since_last_journal"] == 0

    def test_past_journal_reports_positive_days(self, tmp_path):
        past = (date.today() - timedelta(days=5)).isoformat()
        data_dir, journals_dir = _make_archive(
            tmp_path, [_fragment_path("2026-01-01"), _fragment_path(past)]
        )

        check, _issue = _check_data_dir(data_dir=data_dir, journals_dir=journals_dir)

        assert check["last_journal_date"] == past
        assert check["days_since_last_journal"] == 5

    def test_impossible_calendar_date_is_not_the_newest_journal(self, tmp_path):
        data_dir, journals_dir = _make_archive(tmp_path, [_fragment_path("2026-02-30")])

        check, _issue = _check_data_dir(data_dir=data_dir, journals_dir=journals_dir)

        # The filename counts as a canonical fragment, but its date is not a
        # real calendar day, so it can never be the newest journal.
        assert check["journal_count"] == 1
        assert check["last_journal_date"] is None
        assert check["days_since_last_journal"] is None


class TestDataDirectoryScanCompleteness:
    """sol audit 8: the freshness answer says when its scan was incomplete."""

    def test_complete_scan_reports_scan_complete_true(self, tmp_path):
        data_dir, journals_dir = _make_archive(tmp_path, [_fragment_path("2026-01-01")])

        check, issue = _check_data_dir(data_dir=data_dir, journals_dir=journals_dir)

        assert check["scan_complete"] is True
        assert check["status"] == "ok"
        assert "unreadable_paths" not in check
        assert check["days_since_last_journal"] is not None
        assert issue == ""

    def test_incomplete_scan_warns_and_hides_freshness(self, tmp_path, monkeypatch):
        """Unreadable paths may hold the newest journal: warning, days unknown."""
        import tools.health as health_module
        from tools.lib.journal_files import JournalFileScan, JournalFileStat

        data_dir, journals_dir = _make_archive(tmp_path, [])
        data_dir.mkdir(parents=True, exist_ok=True)
        blocked = journals_dir / "2026" / "03"
        kept = journals_dir / "2026" / "01" / "life-index_2026-01-01_001.md"

        def fake_scan(_journals_dir):
            return JournalFileScan(
                stats=(JournalFileStat(path=kept, mtime=0.0, size=10),),
                unreadable_paths=(blocked,),
            )

        monkeypatch.setattr(health_module, "scan_journal_files", fake_scan)
        check, issue = _check_data_dir(data_dir=data_dir, journals_dir=journals_dir)

        assert check["scan_complete"] is False
        assert check["status"] == "warning"
        # Counts and date come from the same scan's readable remainder...
        assert check["journal_count"] == 1
        assert check["last_journal_date"] == "2026-01-01"
        # ...but the staleness number is explicitly unknown, not stale.
        assert check["days_since_last_journal"] is None
        assert check["unreadable_paths"] == [str(blocked)]
        assert "could not be read" in issue
        assert str(journals_dir) in issue

    def test_empty_scan_is_complete_not_incomplete(self, tmp_path):
        data_dir, journals_dir = _make_archive(tmp_path, [])

        check, _issue = _check_data_dir(data_dir=data_dir, journals_dir=journals_dir)

        assert check["scan_complete"] is True
        assert check["journal_count"] == 0
        assert check["last_journal_date"] is None
        assert check["days_since_last_journal"] is None
