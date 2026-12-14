"""``write`` never accepts a ``kind`` key (M1A raw-fragment identity).

``kind`` is the file-kind declaration owned by the tool that writes the file:
a journal written by ``write`` is never a ``kind: fragment`` raw fragment and
never a ``kind: digest`` day digest. The payload check refuses it by name,
and a second post-render read-back refuses a rendered journal that carries a
``kind`` key even if the payload check were bypassed.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tools.lib.frontmatter import parse_frontmatter
from tools.write_journal.core import write_journal


@pytest.fixture()
def data_dir(tmp_path, monkeypatch):
    data = tmp_path / "Life-Index"
    (data / "Journals").mkdir(parents=True)
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data))
    return data


def _journals_tree(data_dir: Path) -> list[str]:
    journals = data_dir / "Journals"
    return sorted(path.relative_to(journals).as_posix() for path in journals.rglob("*"))


@pytest.mark.parametrize("kind_value", ["fragment", "digest"])
def test_write_refuses_a_kind_key_by_name(data_dir, kind_value: str):
    result = write_journal(
        {"content": "正文", "date": "2026-01-05", "kind": kind_value, "topic": ["work"]}
    )

    assert result["success"] is False
    assert result["error"]["code"] == "E0001"
    assert result["error"]["details"]["field"] == "kind"
    assert _journals_tree(data_dir) == [], "nothing may be written"


def test_write_refuses_a_disguised_kind_spelling(data_dir):
    """A key that only becomes ``kind`` after rendering is refused too."""
    result = write_journal({"content": "正文", "date": "2026-01-05", "kind": "fragment"})

    assert result["success"] is False
    assert result["error"]["code"] == "E0001"
    assert result["error"]["details"]["field"] == "kind"
    assert _journals_tree(data_dir) == []


def test_write_post_render_guard_refuses_a_spoofed_kind(data_dir, monkeypatch):
    """Even if the payload check were bypassed, the read-back refuses.

    The post-render check reads the final rendered journal with the public
    reader: a ``kind`` key there means the payload forged a file shape the
    key rules did not catch. Nothing is written.
    """
    monkeypatch.setattr(
        "tools.write_journal.core._payload_spells_reserved_key", lambda _data: None
    )

    result = write_journal({"content": "正文", "date": "2026-01-05", "kind": "fragment"})

    assert result["success"] is False
    assert result["error"]["code"] == "E0001"
    assert result["error"]["details"]["field"] == "kind"
    assert _journals_tree(data_dir) == []


def test_a_successful_write_stores_no_kind(data_dir):
    result = write_journal({"content": "正文", "date": "2026-01-05", "topic": ["work"]})

    assert result["success"] is True, result
    written = Path(result["journal_path"])
    metadata, _body = parse_frontmatter(written.read_text(encoding="utf-8"))
    assert "kind" not in metadata
    assert metadata["id"] == result["id"]
