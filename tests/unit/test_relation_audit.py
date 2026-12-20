"""Unit tests for the shared ``related_entries`` relation audit (Slice 3A).

Covers the shared helper (``tools.lib.relation_audit.audit_related_entries``)
and both of its consumers — the ``verify`` ``related_entries`` check and the
maintenance ``check_orphan_related_entries`` check — on sandbox data
directories only. Nothing here touches a real user data directory.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tools.lib.relation_audit import (
    REASON_INVALID_SHAPE,
    REASON_INVALID_TARGET,
    REASON_MISSING_TARGET,
    REASON_SELF_LINK,
    RelationAuditReport,
    audit_related_entries,
)
from tools.maintenance.checks import check_orphan_related_entries
from tools.verify.core import run_verify

DAY = "2026-03-07"


# ── Sandbox file helpers ────────────────────────────────────────────


def _fragment_rel(day: str, seq: int = 1) -> str:
    return f"Journals/{day[:4]}/{day[5:7]}/life-index_{day}_{seq:03d}.md"


def _digest_rel(day: str) -> str:
    return f"Journals/{day[:4]}/{day[5:7]}/digest_{day}.md"


def _write(data_dir: Path, rel: str, frontmatter: str, body: str = "body") -> Path:
    target = data_dir / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(f"---\n{frontmatter}\n---\n\n{body}\n", encoding="utf-8")
    return target


def _related_line(items: list[Any]) -> str:
    # Strings go out as YAML double-quoted scalars (which treat "\" as an
    # escape character); anything else keeps its literal YAML rendering.
    parts = []
    for item in items:
        if isinstance(item, str):
            parts.append('"' + item.replace("\\", "\\\\") + '"')
        else:
            parts.append(str(item))
    return "related_entries: [" + ", ".join(parts) + "]"


def _fragment(
    data_dir: Path,
    *,
    day: str = DAY,
    seq: int = 1,
    related: list[Any] | None = None,
    raw_fragment: bool = False,
) -> Path:
    lines = [f'title: "F{seq}"', f"date: {day}"]
    if raw_fragment:
        lines.append('kind: "fragment"')
        lines.append('id: "' + "a" * 32 + '"')
    if related is not None:
        lines.append(_related_line(related))
    return _write(data_dir, _fragment_rel(day, seq), "\n".join(lines))


def _digest(
    data_dir: Path,
    *,
    day: str = DAY,
    related: list[Any] | None = None,
) -> Path:
    lines = [
        'kind: "digest"',
        'level: "day"',
        'id: "' + "d" * 32 + '"',
        "revision: 1",
        "schema_version: 3",
        f'date: "{day}"',
        'day_boundary: "04:00"',
        "inputs: []",
        'written_at: "2026-03-08T01:00:00+00:00"',
    ]
    if related is not None:
        lines.append(_related_line(related))
    return _write(data_dir, _digest_rel(day), "\n".join(lines))


def _audit(data_dir: Path) -> RelationAuditReport:
    return audit_related_entries(user_data_dir=data_dir, journals_dir=data_dir / "Journals")


def _issue_tuples(report: RelationAuditReport) -> list[tuple[str, str, str, str]]:
    return [
        (issue.source_path, issue.source_kind, issue.target, issue.reason)
        for issue in report.issues
    ]


# ── The shared audit helper ─────────────────────────────────────────


class TestAuditCleanArchives:
    def test_empty_archive_without_journals_dir_is_clean_and_complete(self, tmp_path: Path) -> None:
        report = _audit(tmp_path)

        assert report.files_scanned == 0
        assert report.journals_scanned == 0
        assert report.digests_scanned == 0
        assert report.issues == ()
        assert report.complete is True
        # Read-only: the audit never creates the journals tree it scans.
        assert not (tmp_path / "Journals").exists()

    def test_valid_bidirectional_links_are_clean(self, tmp_path: Path) -> None:
        _fragment(tmp_path, related=[_digest_rel(DAY)])
        _digest(tmp_path, related=[_fragment_rel(DAY)])

        report = _audit(tmp_path)

        assert report.issues == ()
        assert report.complete is True
        assert (report.files_scanned, report.journals_scanned, report.digests_scanned) == (
            2,
            1,
            1,
        )

    def test_no_entity_graph_yaml_is_needed(self, tmp_path: Path) -> None:
        """A clean archive passes with no ``entity_graph.yaml`` anywhere."""
        _fragment(tmp_path)
        _digest(tmp_path)

        assert not (tmp_path / "entity_graph.yaml").exists()
        assert _audit(tmp_path).issues == ()

    def test_scans_both_kinds_and_counts_them_separately(self, tmp_path: Path) -> None:
        _fragment(tmp_path, day="2026-03-07")
        _fragment(tmp_path, day="2026-03-08", seq=2)
        _digest(tmp_path, day="2026-03-07")
        _digest(tmp_path, day="2026-03-08")

        report = _audit(tmp_path)

        assert report.files_scanned == 4
        assert report.journals_scanned == 2
        assert report.digests_scanned == 2

    def test_stored_revisions_are_never_scanned(self, tmp_path: Path) -> None:
        _fragment(tmp_path)
        _digest(tmp_path)
        revisions = tmp_path / "Journals" / "2026" / "03" / ".revisions"
        revisions.mkdir(parents=True)
        (revisions / "digest_2026-03-07.rev1.md").write_text(
            '---\nkind: "digest"\n---\n\nstale\n', encoding="utf-8"
        )

        report = _audit(tmp_path)

        assert report.files_scanned == 2
        assert report.complete is True


class TestAuditBrokenTargets:
    def test_dangling_canonical_target_reports_missing_target(self, tmp_path: Path) -> None:
        missing = "Journals/2026/03/digest_2026-03-09.md"
        _fragment(tmp_path, related=[missing])

        report = _audit(tmp_path)

        assert _issue_tuples(report) == [
            (_fragment_rel(DAY), "journal", missing, REASON_MISSING_TARGET)
        ]

    def test_dangling_target_from_a_raw_fragment_is_source_aware(self, tmp_path: Path) -> None:
        """``classify_entry_kind`` distinguishes raw fragments from journals."""
        missing = "Journals/2026/03/digest_2026-03-09.md"
        _fragment(tmp_path, related=[missing], raw_fragment=True)

        report = _audit(tmp_path)

        assert _issue_tuples(report) == [
            (_fragment_rel(DAY), "fragment", missing, REASON_MISSING_TARGET)
        ]

    def test_digest_self_link_reports_self_link(self, tmp_path: Path) -> None:
        _digest(tmp_path, related=[_digest_rel(DAY)])

        report = _audit(tmp_path)

        assert _issue_tuples(report) == [
            (_digest_rel(DAY), "digest", _digest_rel(DAY), REASON_SELF_LINK)
        ]

    def test_fragment_self_link_reports_self_link(self, tmp_path: Path) -> None:
        _fragment(tmp_path, related=[_fragment_rel(DAY)])

        report = _audit(tmp_path)

        assert _issue_tuples(report) == [
            (_fragment_rel(DAY), "journal", _fragment_rel(DAY), REASON_SELF_LINK)
        ]

    @pytest.mark.parametrize(
        ("target", "label"),
        [
            ("../outside.md", "../outside.md"),
            (
                "Journals/2026/03/../04/life-index_2026-04-01_001.md",
                "Journals/2026/03/../04/life-index_2026-04-01_001.md",
            ),
            ("digest_2026-03-07.md", "digest_2026-03-07.md"),
            (
                "Journals/2026/03/.revisions/digest_2026-03-07.md",
                "Journals/2026/03/.revisions/digest_2026-03-07.md",
            ),
            ("Journals/2026/03/monthly_2026-03.md", "Journals/2026/03/monthly_2026-03.md"),
            (
                "Journals/2026/03/life-index_2026-04-01_001.md",
                "Journals/2026/03/life-index_2026-04-01_001.md",
            ),
            (
                "Journals/2026/02/life-index_2026-02-30_001.md",
                "Journals/2026/02/life-index_2026-02-30_001.md",
            ),
            (
                "Journals\\2026\\03\\digest_2026-03-07.md",
                "Journals\\2026\\03\\digest_2026-03-07.md",
            ),
            ("", ""),
            (42, "int"),
        ],
    )
    def test_invalid_targets_report_invalid_target(
        self, tmp_path: Path, target: Any, label: str
    ) -> None:
        _fragment(tmp_path, related=[target])

        report = _audit(tmp_path)

        assert _issue_tuples(report) == [
            (_fragment_rel(DAY), "journal", label, REASON_INVALID_TARGET)
        ]

    def test_malformed_scalar_reports_invalid_shape(self, tmp_path: Path) -> None:
        _write(
            tmp_path,
            _fragment_rel(DAY),
            'title: "F"\ndate: 2026-03-07\nrelated_entries: "oops"',
        )

        report = _audit(tmp_path)

        assert _issue_tuples(report) == [
            (_fragment_rel(DAY), "journal", "str", REASON_INVALID_SHAPE)
        ]

    def test_duplicate_broken_targets_are_reported_once(self, tmp_path: Path) -> None:
        missing = "Journals/2026/03/digest_2026-03-09.md"
        _fragment(tmp_path, related=[missing, missing])

        report = _audit(tmp_path)

        assert len(report.issues) == 1
        assert report.issues[0].reason == REASON_MISSING_TARGET

    def test_issues_are_sorted_by_source_target_reason(self, tmp_path: Path) -> None:
        """Two sources with multiple broken targets come out fully sorted."""
        early_missing = "Journals/2026/01/digest_2026-01-01.md"
        late_missing = "Journals/2026/12/digest_2026-12-01.md"
        _digest(tmp_path, day="2026-03-08", related=[late_missing, early_missing])
        _fragment(tmp_path, day="2026-02-01", related=[late_missing])

        report = _audit(tmp_path)

        assert _issue_tuples(report) == [
            (_fragment_rel("2026-02-01"), "journal", late_missing, REASON_MISSING_TARGET),
            (_digest_rel("2026-03-08"), "digest", early_missing, REASON_MISSING_TARGET),
            (_digest_rel("2026-03-08"), "digest", late_missing, REASON_MISSING_TARGET),
        ]

    def test_unreadable_bytes_make_the_scan_incomplete(self, tmp_path: Path) -> None:
        """An unreadable file never turns into a silent clean pass."""
        broken = tmp_path / _fragment_rel(DAY)
        broken.parent.mkdir(parents=True, exist_ok=True)
        broken.write_bytes(
            b"---\ntitle: broken\ndate: 2026-03-07\nrelated_entries: []\n---\n\n\xff\xfe\n"
        )
        other_missing = "Journals/2026/03/digest_2026-03-09.md"
        _fragment(tmp_path, day="2026-03-08", seq=2, related=[other_missing])

        report = _audit(tmp_path)

        assert report.unreadable_files == (_fragment_rel(DAY),)
        assert report.unreadable_directories == ()
        assert report.complete is False
        # The readable file's broken reference is still found and reported.
        assert _issue_tuples(report) == [
            (_fragment_rel("2026-03-08", seq=2), "journal", other_missing, REASON_MISSING_TARGET)
        ]
        # Both files were enumerated; only one could be read.
        assert report.files_scanned == 2
        assert report.journals_scanned == 2

    def test_audit_never_modifies_or_creates_anything(self, tmp_path: Path) -> None:
        _fragment(tmp_path, related=["Journals/2026/03/digest_2026-03-09.md"])
        _digest(tmp_path, related=[_fragment_rel(DAY)])
        (tmp_path / "entity_graph.yaml").write_text("entities: []\n", encoding="utf-8")
        before = {
            path.relative_to(tmp_path).as_posix(): path.read_bytes()
            for path in sorted(tmp_path.rglob("*"))
            if path.is_file()
        }
        before_paths = {path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob("*")}

        report = _audit(tmp_path)

        after = {
            path.relative_to(tmp_path).as_posix(): path.read_bytes()
            for path in sorted(tmp_path.rglob("*"))
            if path.is_file()
        }
        assert after == before
        assert {
            path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob("*")
        } == before_paths
        assert report.complete is True


# ── Consumer: maintenance check_orphan_related_entries ──────────────


class TestOrphanRelatedEntriesCheck:
    def test_passes_clean_archive_without_entity_graph(self, tmp_path: Path) -> None:
        _fragment(tmp_path, related=[_digest_rel(DAY)])
        _digest(tmp_path, related=[_fragment_rel(DAY)])

        result = check_orphan_related_entries(data_dir=str(tmp_path))

        assert result["category"] == "orphan_related_entries"
        assert result["status"] == "pass"
        details = result["details"]
        assert details["orphans_found"] == 0
        assert details["scan_complete"] is True
        assert details["journals_scanned"] == 1
        assert details["digests_scanned"] == 1
        assert details["files_scanned"] == 2

    def test_missing_journals_dir_is_a_clean_pass(self, tmp_path: Path) -> None:
        result = check_orphan_related_entries(data_dir=str(tmp_path))

        assert result["status"] == "pass"
        assert result["details"]["files_scanned"] == 0
        assert result["details"]["scan_complete"] is True

    def test_flags_dangling_target_with_structured_orphans(self, tmp_path: Path) -> None:
        missing = "Journals/2026/03/digest_2026-03-09.md"
        _fragment(tmp_path, related=[missing])

        result = check_orphan_related_entries(data_dir=str(tmp_path))

        assert result["status"] == "needs-user-action"
        details = result["details"]
        assert details["orphans_found"] == 1
        assert details["scan_complete"] is True
        assert details["orphans"] == [
            {
                "source_file": _fragment_rel(DAY),
                "source_kind": "journal",
                "target": missing,
                "reason": REASON_MISSING_TARGET,
            }
        ]
        assert details["message"] == "1 broken or invalid related_entries reference(s)"

    def test_entity_graph_names_are_never_compared(self, tmp_path: Path) -> None:
        """The removed entity-name comparison cannot flag canonical links."""
        (tmp_path / "entity_graph.yaml").write_text(
            "entities:\n  - primary_name: work\n    aliases: []\n", encoding="utf-8"
        )
        _fragment(tmp_path, related=[_digest_rel(DAY)])
        _digest(tmp_path, related=[_fragment_rel(DAY)])

        result = check_orphan_related_entries(data_dir=str(tmp_path))

        assert result["status"] == "pass"
        assert result["details"]["orphans_found"] == 0

    def test_caps_orphans_at_fifty(self, tmp_path: Path) -> None:
        missing = [
            f"Journals/2026/{month:02d}/digest_2026-{month:02d}-{day:02d}.md"
            for month in range(1, 13)
            for day in range(1, 6)
        ]
        assert len(missing) == 60
        _fragment(tmp_path, related=missing)

        result = check_orphan_related_entries(data_dir=str(tmp_path))

        assert result["status"] == "needs-user-action"
        details = result["details"]
        assert details["orphans_found"] == 60
        assert len(details["orphans"]) == 50
        assert details["orphans"][0]["target"] == missing[0]

    def test_fails_on_an_incomplete_scan(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from tools.maintenance import checks as maintenance_checks

        incomplete = RelationAuditReport(
            files_scanned=3,
            journals_scanned=2,
            digests_scanned=1,
            unreadable_directories=("Journals/2026/03",),
            unreadable_files=("Journals/2026/03/life-index_2026-03-07_001.md",),
        )
        monkeypatch.setattr(
            maintenance_checks, "audit_related_entries", lambda **_kwargs: incomplete
        )

        result = maintenance_checks.check_orphan_related_entries(data_dir=str(tmp_path))

        assert result["status"] == "fail"
        details = result["details"]
        assert details["scan_complete"] is False
        assert details["unreadable_directories"] == ["Journals/2026/03"]
        assert details["unreadable_files"] == ["Journals/2026/03/life-index_2026-03-07_001.md"]
        assert details["files_scanned"] == 3


# ── Consumer: the verify related_entries check ──────────────────────


@pytest.fixture
def verify_sandbox(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Point verify's path getters at a sandbox data directory."""
    journals_dir = tmp_path / "Journals"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(tmp_path))
    monkeypatch.setattr("tools.verify.core.get_journals_dir", lambda: journals_dir)
    monkeypatch.setattr("tools.verify.core.get_by_topic_dir", lambda: tmp_path / "by-topic")
    monkeypatch.setattr("tools.verify.core.get_user_data_dir", lambda: tmp_path, raising=False)
    return tmp_path


def _related_entries_check(result: dict[str, Any]) -> dict[str, Any]:
    return next(check for check in result["checks"] if check["name"] == "related_entries")


class TestVerifyConsumer:
    def test_clean_links_verify_ok(self, verify_sandbox: Path) -> None:
        _fragment(verify_sandbox, related=[_digest_rel(DAY)])
        _digest(verify_sandbox, related=[_fragment_rel(DAY)])

        result = run_verify()
        check = _related_entries_check(result)

        assert check["status"] == "ok"
        assert check["count"] == 0
        assert check["issues"] == []

    def test_broken_digest_link_is_a_warning(self, verify_sandbox: Path) -> None:
        missing = "Journals/2026/03/digest_2026-03-09.md"
        _digest(verify_sandbox, related=[missing])

        result = run_verify()
        check = _related_entries_check(result)

        assert check["status"] == "warning"
        assert check["issues"] == [
            f"{_digest_rel(DAY)}: related_entries missing_target -> {missing}"
        ]
