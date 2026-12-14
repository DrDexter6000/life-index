"""The shared new-form raw-fragment discriminator (``is_new_form_fragment``).

Fragment by the filename kind rule AND ``kind: fragment`` AND a non-empty
trimmed ``id`` — all three, no exceptions. ``edit`` reads it from the
frontmatter snapshot taken inside the lock; ``digest pending`` uses it to
separate raw fragments from structured ``write`` journals on the same day.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tools.lib.journal_files import is_new_form_fragment

FRAGMENT_PATH = Path("Journals/2026/03/life-index_2026-03-07_001.md")
DIGEST_PATH = Path("Journals/2026/03/digest_2026-03-07.md")


@pytest.mark.parametrize(
    ("frontmatter", "expected"),
    [
        ({"kind": "fragment", "id": "a" * 32}, True),
        # ``id`` is trimmed before the emptiness check.
        ({"kind": "fragment", "id": "  a" * 4 + "  "}, True),
        ({"kind": "fragment", "id": "a" * 32, "date": "2026-03-07"}, True),
        # ``kind`` must be exactly the string ``fragment``.
        ({"id": "a" * 32}, False),
        ({"kind": "digest", "id": "a" * 32}, False),
        ({"kind": None, "id": "a" * 32}, False),
        ({"kind": 3, "id": "a" * 32}, False),
        # ``id`` must be a non-empty trimmed string.
        ({"kind": "fragment"}, False),
        ({"kind": "fragment", "id": ""}, False),
        ({"kind": "fragment", "id": "   "}, False),
        ({"kind": "fragment", "id": None}, False),
        ({"kind": "fragment", "id": 123}, False),
        ({"kind": "fragment", "id": ["a"]}, False),
    ],
)
def test_frontmatter_side_of_the_rule(frontmatter: dict, expected: bool):
    assert is_new_form_fragment(FRAGMENT_PATH, frontmatter) is expected


def test_the_filename_must_classify_as_a_fragment():
    """A digest filename never yields a new-form fragment, whatever it says."""
    assert (
        is_new_form_fragment(DIGEST_PATH, {"kind": "fragment", "id": "a" * 32}) is False
    )
    assert (
        is_new_form_fragment(
            Path("Journals/2026/03/notes.md"), {"kind": "fragment", "id": "a" * 32}
        )
        is False
    )


def test_a_structured_write_journal_is_not_a_new_form_fragment():
    """A ``write`` journal has an id but no ``kind`` field at all."""
    assert is_new_form_fragment(FRAGMENT_PATH, {"id": "a" * 32}) is False


def test_the_predicate_is_pure():
    """No I/O: a non-existent path still classifies."""
    missing = Path("Journals/2099/01/life-index_2099-01-01_001.md")
    assert not missing.exists()
    assert is_new_form_fragment(missing, {"kind": "fragment", "id": "a" * 32}) is True
