"""Tests for built-in event detectors."""

import os
import json
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from tools.lib.entity_graph import save_entity_graph

REPO_ROOT = Path(__file__).resolve().parents[2]


class TestNoJournalStreakDetector:
    def test_detects_7_day_gap(self, tmp_path: Path):
        """7+ days without a journal should trigger an event."""
        from tools.lib.event_detectors import check_no_journal_streak

        journals_dir = tmp_path / "Journals"
        old_month = journals_dir / "2026" / "03"
        old_month.mkdir(parents=True)
        old_file = old_month / "life-index_2026-03-28_001.md"
        old_file.write_text("---\ntitle: old\n---\n", encoding="utf-8")
        # Set mtime to 10 days ago
        old_time = time.time() - 10 * 86400
        os.utime(old_file, (old_time, old_time))

        events = check_no_journal_streak({"journals_dir": journals_dir})
        assert len(events) == 1
        assert events[0].type == "no_journal_streak"

    def test_no_event_if_recent_journal(self, tmp_path: Path):
        """Recent journal should not trigger streak event."""
        from tools.lib.event_detectors import check_no_journal_streak

        journals_dir = tmp_path / "Journals" / "2026" / "04"
        journals_dir.mkdir(parents=True)
        (journals_dir / "life-index_2026-04-08_001.md").write_text(
            "---\ntitle: today\n---\n", encoding="utf-8"
        )

        events = check_no_journal_streak({"journals_dir": journals_dir})
        assert len(events) == 0

    def test_no_crash_if_no_journals_dir(self):
        """Missing journals_dir should return empty list."""
        from tools.lib.event_detectors import check_no_journal_streak

        events = check_no_journal_streak({"journals_dir": None})
        assert events == []


class TestMonthlyReviewDueDetector:
    def test_detects_missing_review(self, tmp_path: Path):
        """Last month without generated monthly index should trigger event."""
        from tools.lib.event_detectors import check_monthly_review_due

        check_date = datetime.now() - timedelta(days=30)
        month_str = f"{check_date.year}-{check_date.month:02d}"
        journals_dir = tmp_path / "Journals" / f"{check_date.year}" / f"{check_date.month:02d}"
        journals_dir.mkdir(parents=True)
        (journals_dir / f"life-index_{month_str}-15_001.md").write_text(
            "---\ntitle: test\n---\n", encoding="utf-8"
        )

        events = check_monthly_review_due({"journals_dir": tmp_path / "Journals"})
        matching_events = [
            e for e in events if e.type == "monthly_review_due" and e.data.get("month") == month_str
        ]
        assert len(matching_events) == 1
        event = matching_events[0]
        assert event.data.get("expected_artifact") == f"index_{month_str}.md"
        assert event.data.get("suggested_command") == f"life-index abstract --month {month_str}"
        assert f"life-index abstract --month {month_str}" in event.message

    def test_no_event_if_monthly_index_exists(self, tmp_path: Path):
        """Existing generated monthly index should not trigger event."""
        from tools.lib.event_detectors import check_monthly_review_due

        check_date = datetime.now() - timedelta(days=30)
        month_str = f"{check_date.year}-{check_date.month:02d}"
        journals_dir = tmp_path / "Journals" / f"{check_date.year}" / f"{check_date.month:02d}"
        journals_dir.mkdir(parents=True)
        (journals_dir / f"life-index_{month_str}-15_001.md").write_text(
            "---\ntitle: test\n---\n", encoding="utf-8"
        )
        (journals_dir / f"index_{month_str}.md").write_text("# Index", encoding="utf-8")

        events = check_monthly_review_due({"journals_dir": tmp_path / "Journals"})
        review_events = [
            e for e in events if e.type == "monthly_review_due" and e.data.get("month") == month_str
        ]
        assert len(review_events) == 0


class TestEntityAuditDueDetector:
    def test_detects_stale_entity_graph(self, tmp_path: Path):
        """entity_graph.yaml > 30 days unmodified should trigger."""
        from tools.lib.event_detectors import check_entity_audit_due

        graph_file = tmp_path / "entity_graph.yaml"
        graph_file.write_text("entities: []", encoding="utf-8")
        old_time = time.time() - 35 * 86400
        os.utime(graph_file, (old_time, old_time))

        events = check_entity_audit_due({"data_dir": tmp_path})
        assert len(events) == 1
        assert events[0].type == "entity_audit_due"

    def test_no_event_if_recently_modified(self, tmp_path: Path):
        """Recently modified entity_graph.yaml should not trigger."""
        from tools.lib.event_detectors import check_entity_audit_due

        graph_file = tmp_path / "entity_graph.yaml"
        graph_file.write_text("entities: []", encoding="utf-8")

        events = check_entity_audit_due({"data_dir": tmp_path})
        assert len(events) == 0

    def test_no_crash_if_no_entity_graph(self, tmp_path: Path):
        """Missing entity_graph.yaml should return empty list."""
        from tools.lib.event_detectors import check_entity_audit_due

        events = check_entity_audit_due({"data_dir": tmp_path})
        assert events == []


class TestEntityProfilesStaleDetector:
    def test_missing_profiles_emit_suggested_materialize_command(self, tmp_path: Path):
        """Existing confirmed graph without generated profiles should trigger a hint."""
        from tools.lib.event_detectors import check_entity_profiles_stale

        save_entity_graph(
            [
                {
                    "id": "actor-alice",
                    "type": "actor",
                    "primary_name": "Alice",
                    "aliases": [],
                    "attributes": {"kind": "human"},
                    "relationships": [],
                    "source": "user",
                    "status": "confirmed",
                }
            ],
            tmp_path / "entity_graph.yaml",
        )

        events = check_entity_profiles_stale({"data_dir": tmp_path})

        assert len(events) == 1
        event = events[0]
        assert event.type == "entity_profiles_stale"
        assert event.severity.value == "info"
        assert "life-index abstract --entities" in event.message
        assert event.data["suggested_command"] == "life-index abstract --entities"
        assert event.data["side_effect"] == "write"
        assert "derived" in event.data["side_effect_note"]
        assert "entity_graph.yaml" in event.data["side_effect_note"]
        assert event.data["reason"] == "missing_profiles"

    def test_materializing_profiles_clears_stale_signal(self, tmp_path: Path, monkeypatch):
        """stale -> materialize -> no stale event."""
        from tools.generate_index.entity_profiles import materialize_entity_profiles
        from tools.lib.event_detectors import check_entity_profiles_stale

        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
        save_entity_graph(
            [
                {
                    "id": "actor-alice",
                    "type": "actor",
                    "primary_name": "Alice",
                    "aliases": [],
                    "attributes": {"kind": "human"},
                    "relationships": [],
                    "source": "user",
                    "status": "confirmed",
                }
            ],
            tmp_path / "entity_graph.yaml",
        )

        assert [event.type for event in check_entity_profiles_stale({"data_dir": tmp_path})] == [
            "entity_profiles_stale"
        ]

        result = materialize_entity_profiles(data_dir=tmp_path)

        assert result["success"] is True
        assert check_entity_profiles_stale({"data_dir": tmp_path}) == []

    def test_cli_materialization_clears_stale_signal(self, tmp_path: Path):
        """The public command clears the health freshness hint."""
        from tools.lib.event_detectors import check_entity_profiles_stale

        save_entity_graph(
            [
                {
                    "id": "actor-alice",
                    "type": "actor",
                    "primary_name": "Alice",
                    "aliases": [],
                    "attributes": {"kind": "human"},
                    "relationships": [],
                    "source": "user",
                    "status": "confirmed",
                }
            ],
            tmp_path / "entity_graph.yaml",
        )
        assert check_entity_profiles_stale({"data_dir": tmp_path})

        proc = subprocess.run(
            [sys.executable, "-m", "tools", "abstract", "--entities", "--json"],
            cwd=REPO_ROOT,
            env={**os.environ, "LIFE_INDEX_DATA_DIR": str(tmp_path)},
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
            check=False,
            encoding="utf-8",
        )

        assert proc.returncode == 0, proc.stderr
        assert json.loads(proc.stdout)[0]["success"] is True
        assert check_entity_profiles_stale({"data_dir": tmp_path}) == []

    def test_graph_hash_change_re_emits_stale_signal(self, tmp_path: Path, monkeypatch):
        """A changed graph hash should make existing profile docs stale."""
        from tools.generate_index.entity_profiles import materialize_entity_profiles
        from tools.lib.event_detectors import check_entity_profiles_stale

        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
        entities = [
            {
                "id": "actor-alice",
                "type": "actor",
                "primary_name": "Alice",
                "aliases": [],
                "attributes": {"kind": "human"},
                "relationships": [],
                "source": "user",
                "status": "confirmed",
            }
        ]
        save_entity_graph(entities, tmp_path / "entity_graph.yaml")
        assert materialize_entity_profiles(data_dir=tmp_path)["success"] is True

        entities[0]["aliases"] = ["Ally"]
        save_entity_graph(entities, tmp_path / "entity_graph.yaml")

        events = check_entity_profiles_stale({"data_dir": tmp_path})

        assert len(events) == 1
        assert events[0].data["reason"] == "source_hash_mismatch"


class TestLibImportRelocations:
    """Shared helpers live in tools.lib; consumers import downward.

    The detector's ``except Exception: return []`` is intentionally broad, so a
    broken import would silently silence it. These tests are non-silent on
    purpose: if the helper imports regress (back to a feature package or the
    CLI entry point) or the lib functions move, they fail loudly instead of
    letting the detector return [] for the wrong reason.
    """

    @staticmethod
    def _write_confirmed_graph(data_dir: Path) -> None:
        save_entity_graph(
            [
                {
                    "id": "actor-alice",
                    "type": "actor",
                    "primary_name": "Alice",
                    "aliases": [],
                    "attributes": {"kind": "human"},
                    "relationships": [],
                    "source": "user",
                    "status": "confirmed",
                }
            ],
            data_dir / "entity_graph.yaml",
        )

    def test_entity_graph_source_hash_is_the_lib_function(self, tmp_path: Path):
        """tools.lib owns the hash; the entity_profiles name is a re-export of it."""
        import hashlib

        from tools.generate_index.entity_profiles import entity_graph_source_hash as profiles_hash
        from tools.lib.entity_graph import entity_graph_source_hash as lib_hash

        assert profiles_hash is lib_hash

        missing = tmp_path / "does_not_exist.yaml"
        assert lib_hash(missing) == "sha256:" + hashlib.sha256(b"").hexdigest()

        graph_path = tmp_path / "entity_graph.yaml"
        graph_path.write_bytes(b"entities: []\n")
        expected = "sha256:" + hashlib.sha256(graph_path.read_bytes()).hexdigest()
        assert lib_hash(graph_path) == expected
        assert profiles_hash(graph_path) == expected

    def test_detector_emits_on_missing_profiles_without_silent_import_failure(self, tmp_path: Path):
        """Confirmed graph + no Entities/index.md must emit (not silently return [])."""
        from tools.lib.event_detectors import check_entity_profiles_stale

        self._write_confirmed_graph(tmp_path)

        events = check_entity_profiles_stale({"data_dir": tmp_path})

        assert len(events) == 1
        event = events[0]
        assert event.type == "entity_profiles_stale"
        assert event.data["reason"] == "missing_profiles"

    def test_detector_emits_on_hash_mismatch_without_silent_import_failure(self, tmp_path: Path):
        """Confirmed graph + a stale Entities/index.md hash must emit."""
        from tools.lib.event_detectors import check_entity_profiles_stale

        self._write_confirmed_graph(tmp_path)
        entities_dir = tmp_path / "Entities"
        entities_dir.mkdir()
        stale_hash = "sha256:" + "0" * 16
        (entities_dir / "index.md").write_text(
            "---\n"
            'generated_by: "life-index abstract --entities"\n'
            f'source_hash: "{stale_hash}"\n'
            "---\n"
            "# Entity Profiles\n",
            encoding="utf-8",
        )

        events = check_entity_profiles_stale({"data_dir": tmp_path})

        assert len(events) == 1
        event = events[0]
        assert event.type == "entity_profiles_stale"
        assert event.data["reason"] == "source_hash_mismatch"

    def test_observability_version_comes_from_program_identity(self):
        """The version lookup reads tools.lib.program_identity, not tools.__main__."""
        from tools.lib import observability
        from tools.lib.program_identity import get_package_version

        assert observability._get_tool_version() == get_package_version()


class TestSchemaMigrationAvailableDetector:
    def test_detects_outdated_schema(self, tmp_path: Path):
        """Journals with old schema version should trigger event."""
        from tools.lib.event_detectors import check_schema_migration_available

        journals_dir = tmp_path / "Journals" / "2025" / "01"
        journals_dir.mkdir(parents=True)
        (journals_dir / "life-index_2025-01-01_001.md").write_text(
            "---\nschema_version: 1\ntitle: old\ndate: 2025-01-01\n---\n",
            encoding="utf-8",
        )

        events = check_schema_migration_available({"journals_dir": tmp_path / "Journals"})
        assert len(events) == 1
        assert events[0].type == "schema_migration_available"


class TestIndexStaleDetector:
    """Staleness uses the per-fragment signature rule, not mtime comparison."""

    @staticmethod
    def _seed(tmp_path: Path, *, with_row: bool = True, tokenizer_version: int | None = None):
        import sqlite3

        from tools.lib.chinese_tokenizer import get_dict_hash
        from tools.lib.search_constants import TOKENIZER_VERSION
        from tools.lib.search_index import FTS_SCHEMA_VERSION

        journals_dir = tmp_path / "Journals" / "2026" / "04"
        journals_dir.mkdir(parents=True)
        index_dir = tmp_path / ".index"
        index_dir.mkdir()

        journal = journals_dir / "life-index_2026-04-08_001.md"
        journal.write_text("---\ntitle: test\ndate: 2026-04-08\n---\n", encoding="utf-8")

        rel_path = "Journals/2026/04/life-index_2026-04-08_001.md"
        stat = journal.stat()
        conn = sqlite3.connect(str(index_dir / "journals_fts.db"))
        try:
            conn.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS journals " "USING fts5(path, title, content)"
            )
            conn.execute("CREATE TABLE IF NOT EXISTS index_meta (key TEXT PRIMARY KEY, value TEXT)")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS fts_file_stats "
                "(path TEXT PRIMARY KEY, mtime REAL NOT NULL, size INTEGER NOT NULL)"
            )
            if with_row:
                conn.execute(
                    "INSERT INTO journals (path, title, content) VALUES (?, ?, ?)",
                    (rel_path, "test", "body"),
                )
                conn.execute(
                    "INSERT OR REPLACE INTO fts_file_stats (path, mtime, size) " "VALUES (?, ?, ?)",
                    (rel_path, stat.st_mtime, stat.st_size),
                )
            conn.execute(
                "INSERT OR REPLACE INTO index_meta (key, value) VALUES (?, ?)",
                (
                    "tokenizer_version",
                    str(TOKENIZER_VERSION if tokenizer_version is None else tokenizer_version),
                ),
            )
            conn.execute(
                "INSERT OR REPLACE INTO index_meta (key, value) VALUES (?, ?)",
                ("schema_version", str(FTS_SCHEMA_VERSION)),
            )
            conn.execute(
                "INSERT OR REPLACE INTO index_meta (key, value) VALUES (?, ?)",
                ("dict_hash", get_dict_hash()),
            )
            conn.commit()
        finally:
            conn.close()
        return journal

    def test_detects_stale_index(self, tmp_path: Path):
        """A live fragment without an FTS row signals a stale index."""
        from tools.lib.event_detectors import check_index_stale

        self._seed(tmp_path, with_row=False)

        events = check_index_stale({"data_dir": tmp_path, "journals_dir": tmp_path / "Journals"})
        stale_events = [e for e in events if e.type == "index_stale"]
        assert len(stale_events) == 1
        assert stale_events[0].data.get("reason") == "signature_mismatch"
        assert stale_events[0].data.get("suggested_command") == "life-index index"

    def test_no_event_if_index_fresh(self, tmp_path: Path):
        """Matching row + signature + current meta should not trigger."""
        from tools.lib.event_detectors import check_index_stale

        self._seed(tmp_path)

        events = check_index_stale({"data_dir": tmp_path, "journals_dir": tmp_path / "Journals"})
        assert not any(e.type == "index_stale" for e in events)

    def test_detects_version_mismatch(self, tmp_path: Path):
        """Tokenizer version mismatch should trigger index_stale (version reason)."""
        from tools.lib.event_detectors import check_index_stale
        from tools.lib.search_constants import TOKENIZER_VERSION

        self._seed(tmp_path, tokenizer_version=TOKENIZER_VERSION - 1)

        events = check_index_stale({"data_dir": tmp_path, "journals_dir": tmp_path / "Journals"})
        stale_events = [e for e in events if e.type == "index_stale"]
        assert len(stale_events) >= 1
        assert stale_events[0].data.get("reason") == "version_mismatch"

    def test_no_version_event_if_meta_current(self, tmp_path: Path):
        """No event when signatures and tokenizer/schema versions are current."""
        from tools.lib.event_detectors import check_index_stale

        self._seed(tmp_path)

        events = check_index_stale({"data_dir": tmp_path, "journals_dir": tmp_path / "Journals"})
        assert not any(e.type == "index_stale" for e in events)
