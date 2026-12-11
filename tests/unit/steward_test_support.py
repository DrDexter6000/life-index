"""Shared builders for the steward command tests (no test cases live here).

Fragments are written by hand (through the digest support builders) so the
exact bytes — and therefore the fingerprint a steward item stores — are known
to the test. The steward file text is built by hand too, so every grammar
case is byte-exact.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tests.unit.digest_test_support import (
    FRAGMENT_A_ID,
    fragment_content,
    write_fragment,
)

SEPARATOR = " ⤷ "
ITEM_A = "a1b2c3d4"
ITEM_B = "b2c3d4e5"
ITEM_C = "c3d4e5f6"
ITEM_D = "d4e5f6a7"
ITEM_E = "e5f6a7b8"
ITEM_F = "f6a7b8c9"

EMPTY_SECTIONS = "## persona\n\n## about\n## watch\n## rules\n## open\n"

FAKE_SHA = "11" * 32
FAKE_SHA_2 = "22" * 32


def fragment(
    data_dir: Path,
    *,
    fragment_id: str = FRAGMENT_A_ID,
    wall_day: str = "2026-03-07",
    seq: int = 1,
    text: str = "今天开始散步。",
) -> Path:
    """One live fragment whose original text is exactly ``text``."""
    return write_fragment(
        data_dir,
        wall_day=wall_day,
        seq=seq,
        content=fragment_content(fragment_id=fragment_id, wall=f"{wall_day}T09:15:00", text=text),
    )


def fragment_line(
    *,
    item_id: str,
    fragment_id: str = FRAGMENT_A_ID,
    sha256: str = FAKE_SHA,
    text: str = "每周三去图书馆。",
    quote: str | None = None,
) -> str:
    """A stored fragment-sourced item line (pending form when ``sha256='-'``)."""
    quote_text = text if quote is None else quote
    return f"- {item_id} {text}{SEPARATOR}{fragment_id}{SEPARATOR}{sha256}{SEPARATOR}{quote_text}"


def pending_line(
    *,
    item_id: str,
    fragment_id: str = FRAGMENT_A_ID,
    text: str = "每周三去图书馆。",
    quote: str | None = None,
) -> str:
    quote_text = text if quote is None else quote
    return f"- {item_id} {text}{SEPARATOR}{fragment_id}{SEPARATOR}-{SEPARATOR}{quote_text}"


def marker_line(*, item_id: str, text: str, marker: str = "inferred") -> str:
    return f"- {item_id} {text}{SEPARATOR}{marker}"


def pointer_line(*, item_id: str, target_id: str, text: str = "") -> str:
    return f"- {item_id} {text}{SEPARATOR}→{target_id}"


def steward_text(
    *,
    persona: str = "语气平静、简短。",
    about: tuple[str, ...] = (),
    watch: tuple[str, ...] = (),
    rules: tuple[str, ...] = (),
    open_section: tuple[str, ...] = (),
) -> str:
    """A request-shaped steward text (no frontmatter; the tool writes that)."""
    lines = ["## persona"]
    if persona:
        lines.append(persona)
    lines.append("")
    lines.append("## about")
    lines.extend(about)
    lines.append("## watch")
    lines.extend(watch)
    lines.append("## rules")
    lines.extend(rules)
    lines.append("## open")
    lines.extend(open_section)
    return "\n".join(lines) + "\n"


def first_write_payload(text: str) -> dict[str, Any]:
    """The payload of a first write: ``expected_sha256`` is exactly null."""
    return {"text": text, "expected_sha256": None, "withdrawn": []}


def write_payload(
    text: str, expected_sha256: str, withdrawn: list[str] | None = None
) -> dict[str, Any]:
    """The payload of a rewrite from the caller's last read."""
    return {
        "text": text,
        "expected_sha256": expected_sha256,
        "withdrawn": withdrawn or [],
    }
