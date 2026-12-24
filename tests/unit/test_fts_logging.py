"""Test that FTS modules use logger instead of print for error handling.

This test provides regression protection for Task 1-3 of POST_AUDIT_TDD_PLAN.
Ensures fts_search.py and fts_update.py use logger for error reporting,
not print() which is unobservable in production.
"""

from pathlib import Path


def test_fts_search_has_logger_instance():
    """fts_search.py 应该有 logger 实例"""
    source = Path("tools/lib/fts_search.py").read_text(encoding="utf-8")
    assert "logger" in source, "fts_search.py 缺少 logger"
    assert "getLogger" in source, "fts_search.py 未初始化 logger"


def test_fts_update_has_logger_instance():
    """fts_update.py 应该有 logger 实例"""
    source = Path("tools/lib/fts_update.py").read_text(encoding="utf-8")
    assert "logger" in source, "fts_update.py 缺少 logger"
    assert "getLogger" in source, "fts_update.py 未初始化 logger"


def test_fts_search_no_print_in_error_handling():
    """fts_search.py 的异常处理不应使用 print()"""
    source = Path("tools/lib/fts_search.py").read_text(encoding="utf-8")
    lines = source.split("\n")

    for i, line in enumerate(lines):
        if "except" in line and ":" in line:
            # 检查 except 块后续 5 行是否有 print(
            block = "\n".join(lines[i : i + 6])
            assert (
                "print(" not in block
            ), f"fts_search.py line {i + 1}: except 块使用了 print()，应使用 logger"


def test_fts_update_no_print_in_error_handling():
    """fts_update.py 的异常处理不应使用 print()"""
    source = Path("tools/lib/fts_update.py").read_text(encoding="utf-8")
    lines = source.split("\n")

    for i, line in enumerate(lines):
        if "except" in line and ":" in line:
            block = "\n".join(lines[i : i + 6])
            assert (
                "print(" not in block
            ), f"fts_update.py line {i + 1}: except 块使用了 print()，应使用 logger"


def test_fts_search_exception_handler_calls_logger():
    """fts_search.py 的异常处理应调用 logger"""
    source = Path("tools/lib/fts_search.py").read_text(encoding="utf-8")
    lines = source.split("\n")

    found_logger_call = False
    for i, line in enumerate(lines):
        if "except" in line and ":" in line:
            block = "\n".join(lines[i : i + 6])
            if "logger." in block:
                found_logger_call = True
                break

    assert (
        found_logger_call
    ), "fts_search.py 的 except 块未调用 logger（应为 logger.error 或 logger.warning）"


def test_fts_update_exception_handler_calls_logger():
    """fts_update.py 的异常处理应调用 logger"""
    source = Path("tools/lib/fts_update.py").read_text(encoding="utf-8")
    lines = source.split("\n")

    found_logger_call = False
    for i, line in enumerate(lines):
        if "except" in line and ":" in line:
            block = "\n".join(lines[i : i + 6])
            if "logger." in block:
                found_logger_call = True
                break

    assert (
        found_logger_call
    ), "fts_update.py 的 except 块未调用 logger（应为 logger.error 或 logger.warning）"


def _create_new_schema_db(db_path: Path, content: str = "alpha beta gamma") -> None:
    import sqlite3

    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("""
            CREATE VIRTUAL TABLE journals USING fts5(
                path, title UNINDEXED, title_segmented, content, date,
                location, weather, topic, project, tags, mood, people,
                file_hash UNINDEXED, modified_time UNINDEXED
            )
            """)
        conn.execute(
            """
            INSERT INTO journals (
                path, title, title_segmented, content, date, location, weather,
                topic, project, tags, mood, people, file_hash, modified_time
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "Journals/2026/03/life-index_2026-03-10_001.md",
                "New schema",
                "New schema",
                content,
                "2026-03-10",
                "Lagos",
                "Sunny",
                '["work"]',
                "Life Index",
                '["fts"]',
                '["happy"]',
                '["Alice"]',
                "hash-new",
                "2026-03-10T10:00:00",
            ),
        )
        conn.commit()
    finally:
        conn.close()


def test_syntax_error_logs_and_does_not_retry_legacy_schema(tmp_path: Path, caplog) -> None:
    from tools.lib import fts_search

    db_path = tmp_path / "syntax_fts.db"
    _create_new_schema_db(db_path)

    with caplog.at_level("ERROR"):
        results = fts_search.search_fts(db_path, "alpha AND (")

    assert results == []
    assert "fts5: syntax error" in caplog.text.lower()
    assert "old schema" not in caplog.text.lower()
    assert "FTS primary query failed" not in caplog.text
    assert "syntax error" in (fts_search.get_last_fts_error() or "").lower()


def test_an_index_of_an_older_schema_is_reported_not_trusted(tmp_path: Path) -> None:
    """The caller then searches the files; the next index update rebuilds it."""
    import sqlite3

    from tools.lib import fts_search

    db_path = tmp_path / "old_journals_fts.db"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("CREATE VIRTUAL TABLE journals USING fts5(path, title, content, date)")
        conn.commit()
    finally:
        conn.close()

    assert fts_search.search_fts(db_path, "Legacy") == []
    assert fts_search.get_last_fts_error()
