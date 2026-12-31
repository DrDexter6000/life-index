"""M1A raw-fragment identity hardening for ``edit``.

Two contracts, both decided inside the journals lock on the frontmatter as it
is on disk (changing ``kind`` in the same call cannot bypass them):

- ``kind`` is frozen on **every** journal file — legacy and new-form: setting,
  replacing, clearing or removing it through ``frontmatter_updates`` fails
  closed (``E0001`` content-update refusal on a non-new-form file, the same
  pattern as ``id`` / ``notes_boundary``; ``E0505`` on a new-form fragment).
- A new-form raw fragment additionally refuses every interpretive metadata
  field and the ``weather`` backfill with ``E0505``: raw fragments keep only
  the original words and facts; corrections belong in ``fragment note``,
  interpretation and the day's weather belong in the ``digest``. Legitimate
  factual updates (``location``, ``date``, ``links`` — exactly the fields the
  CLI exposes) keep working; ``attachments`` has no CLI flag for raw
  fragments and is refused like every other key outside the allowlist.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tools.edit_journal import edit_journal
from tools.lib.frontmatter import parse_frontmatter

STORED_ID = "0123456789abcdef0123456789abcdef"


@pytest.fixture()
def data_dir(tmp_path, monkeypatch):
    data = tmp_path / "Life-Index"
    (data / "Journals").mkdir(parents=True)
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data))
    return data


def _legacy_journal(data_dir: Path) -> Path:
    """A structured ``write`` journal: an id, but no ``kind`` field at all."""
    path = data_dir / "Journals" / "2026" / "01" / "life-index_2026-01-05_001.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        (
            "---\n"
            'title: "Legacy"\n'
            "date: 2026-01-05\n"
            f'id: "{STORED_ID}"\n'
            'weather: "Sunny"\n'
            'location: "Test City"\n'
            "---\n\n"
            "Legacy body.\n"
        ).encode("utf-8")
    )
    return path


def _new_form_fragment(data_dir: Path) -> Path:
    """A raw fragment: ``kind: fragment`` plus a non-empty ``id``."""
    path = data_dir / "Journals" / "2026" / "01" / "life-index_2026-01-05_002.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        (
            "---\n"
            "schema_version: 3\n"
            'kind: "fragment"\n'
            f'id: "{STORED_ID}"\n'
            'expressed_at: "2026-01-05T21:30:00+08:00"\n'
            'ingested_at: "2026-01-05T21:31:00+08:00"\n'
            "---\n\n"
            "The user's own words.\n"
        ).encode("utf-8")
    )
    return path


class TestKindIsFrozenOnEveryJournal:
    def test_legacy_journal_refuses_setting_kind(self, data_dir):
        path = _legacy_journal(data_dir)
        before = path.read_bytes()

        result = edit_journal(path, {"kind": "digest"})

        assert result["success"] is False
        assert result["error"]["code"] == "E0001"
        assert result["error"]["details"]["field"] == "kind"
        assert path.read_bytes() == before

    def test_legacy_journal_refuses_clearing_kind(self, data_dir):
        """Clearing (empty string) and removing (None) fail closed too."""
        path = _legacy_journal(data_dir)
        before = path.read_bytes()

        result = edit_journal(path, {"kind": ""})

        assert result["success"] is False
        assert result["error"]["code"] == "E0001"
        assert result["error"]["details"]["field"] == "kind"
        assert path.read_bytes() == before

        result = edit_journal(path, {"kind": None})
        assert result["success"] is False
        assert result["error"]["code"] == "E0001"
        assert path.read_bytes() == before

    def test_new_form_fragment_refuses_kind_with_E0505(self, data_dir):
        path = _new_form_fragment(data_dir)
        before = path.read_bytes()

        result = edit_journal(path, {"kind": "digest"})

        assert result["success"] is False
        assert result["error"]["code"] == "E0505"
        assert result["error"]["details"]["field"] == "kind"
        assert path.read_bytes() == before

    def test_setting_kind_in_the_same_call_cannot_bypass_the_identity(self, data_dir):
        """The identity is read from the locked snapshot, not from the request."""
        path = _new_form_fragment(data_dir)
        before = path.read_bytes()

        # Pretend the request downgrades its own kind while touching an
        # interpretive field: the on-disk frontmatter still says fragment.
        result = edit_journal(path, {"kind": "digest", "topic": ["work"]})

        assert result["success"] is False
        assert result["error"]["code"] == "E0505"
        assert path.read_bytes() == before


class TestNewFormFragmentInterpretationRefused:
    @pytest.mark.parametrize(
        "field", ["title", "topic", "mood", "tags", "abstract", "project", "people"]
    )
    def test_interpretive_field_is_refused_with_E0505(self, data_dir, field: str):
        path = _new_form_fragment(data_dir)
        before = path.read_bytes()

        result = edit_journal(
            path, {field: ["work"] if field in ("topic", "mood", "tags", "people") else "x"}
        )

        assert result["success"] is False
        assert result["error"]["code"] == "E0505"
        assert result["error"]["details"]["field"] == field
        assert "digest" in result["error"]["message"]
        assert path.read_bytes() == before

    def test_weather_backfill_is_refused_with_E0505(self, data_dir):
        path = _new_form_fragment(data_dir)
        before = path.read_bytes()

        result = edit_journal(path, {"weather": "多云"})

        assert result["success"] is False
        assert result["error"]["code"] == "E0505"
        assert result["error"]["details"]["field"] == "weather"
        assert "digest" in result["error"]["message"]
        assert path.read_bytes() == before

    def test_clearing_an_interpretive_field_is_refused_too(self, data_dir):
        """A stored title cannot be stripped from a raw fragment either."""
        path = data_dir / "Journals" / "2026" / "01" / "life-index_2026-01-05_003.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(
            (
                "---\n"
                'kind: "fragment"\n'
                f'id: "{STORED_ID}"\n'
                'title: "Host-given title"\n'
                "---\n\n"
                "Words.\n"
            ).encode("utf-8")
        )
        before = path.read_bytes()

        result = edit_journal(path, {"title": ""})

        assert result["success"] is False
        assert result["error"]["code"] == "E0505"
        assert result["error"]["details"]["field"] == "title"
        assert path.read_bytes() == before


class TestNewFormFragmentFactualUpdatesKeepWorking:
    def test_location_alone_is_accepted_without_weather(self, data_dir):
        path = _new_form_fragment(data_dir)

        result = edit_journal(path, {"location": "Beijing, China"})

        assert result["success"] is True, result
        metadata, _body = parse_frontmatter(path.read_text(encoding="utf-8"))
        assert metadata["location"] == "Beijing, China"

    def test_date_and_links_are_accepted(self, data_dir):
        path = _new_form_fragment(data_dir)

        result = edit_journal(
            path,
            {
                "date": "2026-01-05",
                "links": ["https://example.com/a"],
            },
        )

        assert result["success"] is True, result
        metadata, _body = parse_frontmatter(path.read_text(encoding="utf-8"))
        assert metadata["date"] == "2026-01-05"
        assert metadata["links"] == ["https://example.com/a"]
        # The raw fragment's protected fields are untouched.
        assert metadata["kind"] == "fragment"
        assert metadata["id"] == STORED_ID
        assert metadata["expressed_at"] == "2026-01-05T21:30:00+08:00"

    def test_attachments_is_refused_like_the_closed_allowlist_says(self, data_dir):
        """``attachments`` has no CLI flag for raw fragments, so Python refuses too."""
        path = _new_form_fragment(data_dir)
        before = path.read_bytes()

        result = edit_journal(
            path,
            {"attachments": [{"filename": "old.png", "rel_path": "../../../attachments/x.png"}]},
        )

        assert result["success"] is False
        assert result["error"]["code"] == "E0505"
        assert result["error"]["details"]["field"] == "attachments"
        assert path.read_bytes() == before

    @pytest.mark.parametrize("field", ["expressed_at", "source", "reply_to", "ingested_at"])
    def test_identity_fields_stay_refused_with_E0505(self, data_dir, field: str):
        path = _new_form_fragment(data_dir)
        before = path.read_bytes()

        result = edit_journal(path, {field: "2026-01-06T00:00:00+08:00"})

        assert result["success"] is False
        assert result["error"]["code"] == "E0505"
        assert result["error"]["details"]["field"] == field
        assert path.read_bytes() == before

    def test_body_edits_stay_refused_with_E0505(self, data_dir):
        path = _new_form_fragment(data_dir)
        before = path.read_bytes()

        result = edit_journal(path, {}, append_content="more words")

        assert result["success"] is False
        assert result["error"]["code"] == "E0505"
        assert path.read_bytes() == before


class TestNewFormFragmentClosedAllowlist:
    """sol audit 2: the editable surface is a closed allowlist, not a blocklist.

    Exactly ``location`` / ``date`` / ``links`` may be edited; every other key
    — identity, interpretation, weather, attachments, or any key the old
    blocklist never named — is refused inside the lock with ``E0505``, so CLI
    and Python callers cannot drift apart and a malformed value cannot sneak
    in under an unanticipated name.
    """

    @pytest.mark.parametrize(
        "field",
        [
            # Identity / stored bookkeeping.
            "id",
            "kind",
            "notes_boundary",
            "content",
            "expressed_at",
            "ingested_at",
            "source",
            "reply_to",
            "schema_version",
            # Interpretation and the day's weather.
            "title",
            "topic",
            "mood",
            "tags",
            "abstract",
            "project",
            "people",
            "weather",
            # Factual-looking keys outside the allowlist.
            "place",
            "occurred",
            "related_entries",
            "add_related_entries",
            # Anything unanticipated.
            "unknown_key",
        ],
    )
    def test_any_field_outside_the_allowlist_is_refused_with_E0505(self, data_dir, field):
        path = _new_form_fragment(data_dir)
        before = path.read_bytes()

        result = edit_journal(path, {field: "x"})

        assert result["success"] is False
        assert result["error"]["code"] == "E0505"
        assert result["error"]["details"]["field"] == field
        assert path.read_bytes() == before

    def test_malformed_place_value_is_refused_immediately(self, data_dir):
        """``place={"lat": 200}`` is refused in the lock, bytes unchanged."""
        path = _new_form_fragment(data_dir)
        before = path.read_bytes()

        result = edit_journal(path, {"place": {"lat": 200}})

        assert result["success"] is False
        assert result["error"]["code"] == "E0505"
        assert result["error"]["details"]["field"] == "place"
        assert path.read_bytes() == before

    def test_clearing_a_disallowed_field_is_refused_too(self, data_dir):
        """Setting a key to ``None`` is still an attempt to edit that key."""
        path = _new_form_fragment(data_dir)
        before = path.read_bytes()

        result = edit_journal(path, {"expressed_at": None})

        assert result["success"] is False
        assert result["error"]["code"] == "E0505"
        assert result["error"]["details"]["field"] == "expressed_at"
        assert path.read_bytes() == before

    def test_the_allowlist_itself_is_exactly_the_five_factual_operations(self):
        from tools.edit_journal import _NEW_FORM_FRAGMENT_ALLOWED_EDIT_FIELDS

        assert _NEW_FORM_FRAGMENT_ALLOWED_EDIT_FIELDS == frozenset(
            {"location", "date", "links", "add_attachments", "remove_attachments"}
        )
