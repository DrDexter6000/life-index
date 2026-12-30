"""Contract: deleting an entry loses nothing, and what is deleted stays deleted.

The commands run through their real CLI entry points on an isolated data
directory. "Nothing is lost" is checked on the bytes of the whole directory,
not on what the commands say about themselves.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

from tools.digest.prepare import prepare_day
from tools.digest.show import show_digest
from tools.digest.write import write_digest
from tools.fragment.__main__ import main as fragment_main
from tools.ingest.__main__ import _next_seq_for_date
from tools.ingest.review import next_seq_for_date
from tools.journal import delete as delete_module
from tools.journal.__main__ import main as journal_main
from tools.lib.deleted_entries import DELETED_ENTRIES_ROOT
from tools.lib.file_lock import FileLock, get_journals_lock_path
from tools.lib.relation_audit import audit_related_entries
from tools.maintenance import repair
from tools.maintenance.restore import run_restore_list
from tools.search_journals.core import hierarchical_search
from tools.write_journal.attachments import process_attachments
from tools.write_journal.utils import get_next_sequence

A = "Journals/2026/05/life-index_2026-05-20_001.md"
B = "Journals/2026/05/life-index_2026-05-21_001.md"
DIGEST = "Journals/2026/05/digest_2026-05-20.md"
OWN = "attachments/2026/05/own.txt"
SHARED = "attachments/2026/05/shared.txt"


def _run(capsys, main, *argv: str) -> tuple[int, dict]:
    code = 0
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "argv", ["life-index", *argv])
        try:
            main()
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, json.loads(capsys.readouterr().out)


def _ok(capsys, *argv: str) -> dict:
    code, payload = _run(capsys, journal_main, *argv)
    assert (code, payload["success"], payload["error"]) == (0, True, None), payload
    return payload["data"]


def _refused(capsys, *argv: str) -> dict:
    code, payload = _run(capsys, journal_main, *argv)
    assert (code, payload["success"]) == (1, False), payload
    return payload["error"]


def _delete(capsys, rel_path: str) -> dict:
    seen = _ok(capsys, "delete", "--path", rel_path, "--dry-run")
    return _ok(
        capsys, "delete", "--path", rel_path, "--apply", "--expected-sha256", seen["file_sha256"]
    )


def _put(root: Path, rel_path: str, text: str) -> None:
    path = root / rel_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def _content(root: Path) -> dict[str, bytes]:
    """The user's own files: everything outside caches, indexes and the archive."""
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for area in ("Journals", "attachments")
        for path in (root / area).rglob("*")
        if path.is_file() and not path.name.startswith("index_")
    }


def _found(query: str) -> list[str]:
    return [row["rel_path"] for row in hierarchical_search(query=query)["merged_results"]]


@pytest.fixture
def archive(isolated_data_dir: Path) -> Path:
    _put(isolated_data_dir, OWN, "only the first entry uses this")
    _put(isolated_data_dir, SHARED, "both entries use this")
    _put(
        isolated_data_dir,
        A,
        "---\nid: 0123456789abcdef0123456789abcdef\ntitle: 湖边散步\ndate: 2026-05-20\n"
        f"related_entries: [{B}]\n---\n\n傍晚去湖边走了一圈。\n\n"
        "![](../../../attachments/2026/05/own.txt)\n"
        "![](../../../attachments/2026/05/shared.txt)\n",
    )
    _put(
        isolated_data_dir,
        B,
        f"---\ntitle: 第二天\ndate: 2026-05-21\nrelated_entries: [{A}]\n---\n\n腿有点酸。\n\n"
        "![](../../../attachments/2026/05/shared.txt)\n",
    )
    return isolated_data_dir


def test_preview_reports_what_is_affected_and_changes_nothing(archive: Path, capsys) -> None:
    before = {p: p.read_bytes() for p in archive.rglob("*") if p.is_file()}

    seen = _ok(capsys, "delete", "--path", A, "--dry-run")

    assert {p: p.read_bytes() for p in archive.rglob("*") if p.is_file()} == before
    assert (seen["rel_path"], seen["title"], seen["date"]) == (A, "湖边散步", "2026-05-20")
    assert (seen["dry_run"], seen["applied"], seen["recoverable"]) == (True, False, True)
    assert seen["file_sha256"] == hashlib.sha256((archive / A).read_bytes()).hexdigest()
    assert seen["attachments"]["moves"] == [OWN]
    assert seen["attachments"]["kept"] == [{"rel_path": SHARED, "reason": "shared", "used_by": [B]}]
    assert [row["rel_path"] for row in seen["referenced_by"]] == [B]


def test_delete_then_restore_gives_back_every_byte(archive: Path, capsys) -> None:
    before = _content(archive)
    assert A in _found("湖边")

    done = _delete(capsys, A)

    assert (done["applied"], done["write_outcome"], done["index_status"]) == (
        True,
        "success",
        "complete",
    )
    after = _content(archive)
    assert set(before) - set(after) == {A, OWN}
    assert all(before[path] == data for path, data in after.items())
    assert _found("湖边") == []
    assert not audit_related_entries().issues
    assert [row["rel_path"] for row in _ok(capsys, "list", "--recent")["items"]] == [B]
    assert _ok(capsys, "get", "--path", B)["deleted_related_entries"] == [A]
    listed = _ok(capsys, "list", "--deleted")["items"]
    assert [(row["rel_path"], row["title"]) for row in listed] == [(A, "湖边散步")]
    assert listed[0]["deleted_at"] == done["deleted_at"]

    shown = _ok(capsys, "restore", "--path", A, "--dry-run")
    assert (shown["attachments"], _content(archive)) == ([OWN], after)
    _ok(capsys, "restore", "--path", A, "--apply")

    assert _content(archive) == before
    assert A in _found("湖边")
    assert _ok(capsys, "get", "--path", B)["deleted_related_entries"] == []
    assert _ok(capsys, "list", "--deleted")["items"] == []
    assert _refused(capsys, "restore", "--path", A, "--apply")["code"] == "JOURNAL_NOT_DELETED"


def test_a_digest_is_never_rewritten_and_says_what_is_gone(isolated_data_dir: Path, capsys) -> None:
    def add(day: str, text: str) -> str:
        message = {"text": text, "expressed_at": f"{day}T09:00:00+08:00", "date": day}
        return _run(capsys, fragment_main, "add", "--data", json.dumps(message))[1]["rel_path"]

    covered, linked = add("2026-05-20", "今天很累"), add("2026-05-11", "上周的事")
    written = write_digest(
        {
            "date": "2026-05-20",
            "body": "## 这一天\n\n很累。\n",
            "snapshot": prepare_day("2026-05-20")["snapshot"],
            "related_entries": [linked],
        }
    )
    assert written["success"] is True, written
    digest = (isolated_data_dir / DIGEST).read_bytes()

    for rel_path in (covered, linked):
        done = _delete(capsys, rel_path)
        assert done["referenced_by"] == [{"rel_path": DIGEST, "entry_kind": "digest"}]
    shown = show_digest(date_text="2026-05-20")
    assert (isolated_data_dir / DIGEST).read_bytes() == digest
    assert shown["digest"]["related_entries"] == [linked]
    assert shown["digest"]["deleted_related_entries"] == [linked]
    assert [(row["kind"], row["path"]) for row in shown["stale_reasons"]] == [("missing", covered)]

    for rel_path in (covered, linked):
        _ok(capsys, "restore", "--path", rel_path, "--apply")
    shown = show_digest(date_text="2026-05-20")
    assert (shown["stale"], shown["digest"]["deleted_related_entries"]) == (False, [])


def test_delete_needs_the_version_that_was_previewed(archive: Path, capsys) -> None:
    seen = _ok(capsys, "delete", "--path", A, "--dry-run")
    assert _refused(capsys, "delete", "--path", A, "--apply")["code"] == "JOURNAL_ARGUMENT_INVALID"

    with (archive / A).open("ab") as handle:
        handle.write("后来又补了一句。\n".encode())
    before = _content(archive)
    error = _refused(
        capsys, "delete", "--path", A, "--apply", "--expected-sha256", seen["file_sha256"]
    )

    assert error["code"] == "JOURNAL_CONTENT_CHANGED"
    assert _content(archive) == before


def test_every_refusal_has_its_own_code(archive: Path, capsys) -> None:
    _put(archive, DIGEST, "---\nkind: digest\ndate: 2026-05-20\n---\n\n摘要。\n")
    missing = "Journals/2026/05/life-index_2026-05-20_009.md"
    codes = {
        path: _refused(capsys, "delete", "--path", path, "--dry-run")["code"]
        for path in (DIGEST, missing, "attachments/2026/05/own.txt", "../outside.md")
    }
    assert codes == {
        DIGEST: "JOURNAL_KIND_UNSUPPORTED",
        missing: "JOURNAL_NOT_FOUND",
        "attachments/2026/05/own.txt": "JOURNAL_PATH_INVALID",
        "../outside.md": "JOURNAL_PATH_INVALID",
    }

    done = _delete(capsys, A)
    again = _refused(capsys, "delete", "--path", A, "--dry-run")
    assert again["code"] == "JOURNAL_ALREADY_DELETED"
    assert again["details"]["deleted_at"] == done["deleted_at"]
    read = _refused(capsys, "get", "--path", A)
    assert (read["code"], read["details"]["deleted"]) == ("JOURNAL_NOT_FOUND", True)
    assert read["details"]["restore_command"] == done["restore_command"]


def test_a_file_in_use_is_left_alone(archive: Path, capsys, monkeypatch) -> None:
    seen = _ok(capsys, "delete", "--path", A, "--dry-run")
    before = _content(archive)
    real = Path.replace

    def in_use(self: Path, target: Path) -> Path:
        if self.name == Path(A).name:
            raise PermissionError("used by another process")
        return real(self, target)

    monkeypatch.setattr(Path, "replace", in_use)
    argv = ("delete", "--path", A, "--apply", "--expected-sha256", seen["file_sha256"])
    assert _refused(capsys, *argv)["code"] == "JOURNAL_FILE_BUSY"
    monkeypatch.undo()

    assert _content(archive) == before
    assert not list((archive / DELETED_ENTRIES_ROOT).rglob("*.*"))

    monkeypatch.setattr(delete_module, "FILE_LOCK_TIMEOUT_DEFAULT", 0.2)
    with FileLock(get_journals_lock_path(), timeout=1):
        assert _refused(capsys, *argv)["code"] == "JOURNAL_LOCK_TIMEOUT"


def test_a_write_during_the_move_is_not_swallowed(archive: Path, capsys, monkeypatch) -> None:
    seen = _ok(capsys, "delete", "--path", A, "--dry-run")
    real = repair._write_json_atomic

    def another_program_writes(path: Path, payload: dict) -> None:
        real(path, payload)
        if payload["status"] == "archiving" and payload["original_path"] == A:
            with (archive / A).open("ab") as handle:
                handle.write(b"late words\n")

    monkeypatch.setattr(repair, "_write_json_atomic", another_program_writes)
    error = _refused(
        capsys, "delete", "--path", A, "--apply", "--expected-sha256", seen["file_sha256"]
    )

    assert error["code"] == "JOURNAL_CONTENT_CHANGED"
    assert (archive / A).read_bytes().endswith(b"late words\n")
    assert not (archive / DELETED_ENTRIES_ROOT / A).exists()


def test_index_trouble_is_not_a_failed_delete(archive: Path, capsys, monkeypatch) -> None:
    def broken(rel_path: str) -> None:
        raise RuntimeError("index unavailable")

    monkeypatch.setattr(delete_module, "delete_fts_row", broken)
    done = _delete(capsys, A)

    assert done["applied"] is True
    assert (done["write_outcome"], done["index_status"]) == ("success_degraded", "degraded")
    assert not (archive / A).exists()
    monkeypatch.undo()
    assert _found("湖边") == []


def test_attachments_stay_when_their_use_cannot_be_ruled_out(archive: Path, capsys) -> None:
    unreadable = "Journals/2026/05/life-index_2026-05-22_001.md"
    (archive / unreadable).write_bytes(b"\xff\xfe\x00 not text")

    seen = _ok(capsys, "delete", "--path", A, "--dry-run")

    assert seen["attachments"]["moves"] == []
    assert {row["rel_path"]: row["reason"] for row in seen["attachments"]["kept"]} == {
        OWN: "scan_incomplete",
        SHARED: "shared",
    }
    assert seen["unreadable_paths"] == [unreadable]


def test_a_shared_attachment_returns_with_whichever_entry_returns(archive: Path, capsys) -> None:
    before = _content(archive)
    _delete(capsys, A)
    assert _delete(capsys, B)["attachments"]["moves"] == [SHARED]
    assert _content(archive) == {}

    _ok(capsys, "restore", "--path", A, "--apply")
    assert set(_content(archive)) == {A, OWN, SHARED}
    _ok(capsys, "restore", "--path", B, "--apply")
    assert _content(archive) == before


@pytest.mark.parametrize(
    "reference",
    [
        "![](../../../attachments/2026/05/%E6%B9%96%E8%BE%B9%20%E5%90%88%E5%BD%B1.txt)",
        "![](<../../../attachments/2026/05/湖边 合影.txt>)",
        pytest.param(
            "![](<../../../ATTACHMENTS/2026/05/湖边 合影.TXT>)",
            marks=pytest.mark.skipif(sys.platform != "win32", reason="case matters elsewhere"),
        ),
    ],
)
def test_every_spelling_of_a_shared_attachment_keeps_it(
    archive: Path, capsys, reference: str
) -> None:
    photo = "attachments/2026/05/湖边 合影.txt"
    _put(archive, photo, "a photo")
    with (archive / A).open("ab") as handle:
        handle.write("![](<../../../attachments/2026/05/湖边 合影.txt>)\n".encode())
    with (archive / B).open("ab") as handle:
        handle.write(f"{reference}\n".encode())

    kept = _ok(capsys, "delete", "--path", A, "--dry-run")["attachments"]["kept"]

    assert {"rel_path": photo, "reason": "shared", "used_by": [B]} in kept


@pytest.mark.parametrize("wrapped", [False, True])
def test_a_reference_in_frontmatter_keeps_a_shared_attachment(
    archive: Path, capsys, wrapped: bool
) -> None:
    photo = "attachments/2026/05/湖边 合影.txt"
    _put(archive, photo, "a photo")
    with (archive / A).open("ab") as handle:
        handle.write("![](<../../../attachments/2026/05/湖边 合影.txt>)\n".encode())
    link = "../../../attachments/2026/05/湖边 合影.txt"
    value = link.replace(" ", "\n    ") if wrapped else json.dumps(link)  # json escapes: \\uXXXX
    _put(archive, B, f"---\ndate: 2026-05-21\nattachments:\n- rel_path: {value}\n---\n\n正文\n")

    kept = _ok(capsys, "delete", "--path", A, "--dry-run")["attachments"]["kept"]

    assert {"rel_path": photo, "reason": "shared", "used_by": [B]} in kept


def test_delete_preview_has_no_phantom_attachment_for_spaced_frontmatter_names(
    isolated_data_dir: Path, capsys
) -> None:
    solo = "attachments/2026/05/solo photo.txt"
    shared = "attachments/2026/05/shared photo.txt"
    _put(isolated_data_dir, solo, "solo bytes")
    _put(isolated_data_dir, shared, "shared bytes")
    _put(
        isolated_data_dir,
        A,
        "---\ntitle: 带空格附件\ndate: 2026-05-20\nattachments:\n"
        "- filename: solo photo.txt\n  rel_path: ../../../attachments/2026/05/solo photo.txt\n"
        "- filename: shared photo.txt\n  rel_path: ../../../attachments/2026/05/shared photo.txt\n"
        "---\n\n正文无内联链接。\n",
    )
    _put(
        isolated_data_dir,
        B,
        "---\ntitle: 共用方\ndate: 2026-05-21\n---\n\n"
        "![](<../../../attachments/2026/05/shared photo.txt>)\n",
    )

    seen = _ok(capsys, "delete", "--path", A, "--dry-run")

    assert seen["attachments"] == {
        "moves": [solo],
        "kept": [{"rel_path": shared, "reason": "shared", "used_by": [B]}],
    }


def test_restore_never_replaces_another_file(archive: Path, capsys) -> None:
    _delete(capsys, A)
    _put(archive, OWN, "somebody else's file")
    before = _content(archive)

    error = _refused(capsys, "restore", "--path", A, "--apply")

    assert (error["code"], error["details"]["attachment"]) == ("JOURNAL_RESTORE_TARGET_EXISTS", OWN)
    assert _content(archive) == before


def test_an_older_deleted_copy_is_kept(archive: Path, capsys) -> None:
    first = (archive / A).read_bytes()
    _delete(capsys, A)
    _put(archive, A, "---\ntitle: 重写\ndate: 2026-05-20\n---\n\n另一段话。\n")
    second = (archive / A).read_bytes()

    _delete(capsys, A)

    stored = {p.read_bytes() for p in (archive / DELETED_ENTRIES_ROOT).rglob("life-index_*.md")}
    assert stored == {first, second}
    _ok(capsys, "restore", "--path", A, "--apply")
    assert (archive / A).read_bytes() == second
    listed, exit_code = run_restore_list(data_dir=archive)
    assert exit_code == 0
    # The new version never used OWN, so it waits for the older one.
    assert sorted(row["original_path"] for row in listed["archives"]) == [A, OWN]


def test_a_deleted_number_and_attachment_name_stay_taken(archive: Path, capsys) -> None:
    def next_numbers() -> set[int]:
        return {
            get_next_sequence("2026-05-20"),
            next_seq_for_date("2026-05-20", archive, {}),
            _next_seq_for_date("2026-05-20", archive, {}),
        }

    assert next_numbers() == {2}
    _delete(capsys, A)
    assert next_numbers() == {2}
    _delete(capsys, B)
    (archive / B).parent.rename(archive / "Journals/2026/06")
    assert next_numbers() == {2}

    source = archive.parent / "own.txt"
    source.write_text("a new file with the old name", encoding="utf-8")
    stored = process_attachments([{"source_path": str(source)}], "2026-05-20")
    assert Path(stored[0]["rel_path"]).name not in {"own.txt", "shared.txt"}


def test_a_late_retry_does_not_bring_a_deleted_fragment_back(
    isolated_data_dir: Path, capsys
) -> None:
    def send(text: str, *flags: str) -> tuple[int, dict]:
        message = {
            "text": text,
            "expressed_at": "2026-05-20T09:00:00+08:00",
            "source": {"channel": "chat", "message_id": "m-1"},
        }
        return _run(capsys, fragment_main, "add", "--data", json.dumps(message), *flags)

    _code, first = send("今天很累")
    _delete(capsys, first["rel_path"])
    before = _content(isolated_data_dir)

    for flags in ((), ("--compact",)):
        code, retry = send("今天很累", *flags)
        assert (code, retry["success"], retry["deduplicated"]) == (0, True, True)
        assert (retry["deleted"], retry["rel_path"]) == (True, first["rel_path"])
    code, other = send("另一句话")
    assert (code, other["error"]["code"]) == (1, "E0206")
    assert _content(isolated_data_dir) == before

    _ok(capsys, "restore", "--path", first["rel_path"], "--apply")
    _code, retry = send("今天很累")
    assert retry["deduplicated"] is True and "deleted" not in retry
