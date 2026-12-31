"""Raw-fragment factual-field value & deletion validation for ``edit`` (M1-fix2).

The editable surface of a new-form raw fragment is a **closed allowlist**
(``location`` / ``date`` / ``links`` — exactly the three factual fields the CLI
exposes) and every accepted key is value-checked inside the file lock, before
any file rewrite:

- ``date`` is the fragment's only required field: it can be neither deleted
  nor set to a non-calendar value (``E0001``);
- ``location`` deletes only via an empty value (whitespace normalizes to the
  deletion sentinel) and otherwise stays a single-line string (``E0001``);
- ``links`` deletes via an empty value and otherwise stays a comma-separated
  string or a list of single-line strings (``E0001``);
- ``attachments`` has no CLI flag for raw fragments, so Python refuses it
  with the same ``E0505`` the closed allowlist produces for any other key.

Every refusal leaves the file bytes byte-for-byte untouched.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from tools.edit_journal import _NEW_FORM_FRAGMENT_ALLOWED_EDIT_FIELDS, edit_journal
from tools.edit_journal.__main__ import main
from tools.lib.frontmatter import parse_frontmatter

STORED_ID = "0123456789abcdef0123456789abcdef"
DAY = "2026-04-01"


@pytest.fixture()
def data_dir(tmp_path, monkeypatch):
    data = tmp_path / "Life-Index"
    (data / "Journals").mkdir(parents=True)
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data))
    return data


def _new_form_fragment(
    data_dir: Path, *, with_location: bool = False, with_links: bool = False
) -> Path:
    """A raw fragment: ``kind: fragment`` plus a non-empty ``id``."""
    path = data_dir / "Journals" / "2026" / "04" / f"life-index_{DAY}_001.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    location_line = 'location: "Beijing, China"\n' if with_location else ""
    links_line = 'links: ["https://example.com/a"]\n' if with_links else ""
    path.write_bytes(
        (
            "---\n"
            "schema_version: 3\n"
            'kind: "fragment"\n'
            f'id: "{STORED_ID}"\n'
            f"date: {DAY}\n"
            f"{location_line}"
            f"{links_line}"
            "---\n\n"
            "The user's own words.\n"
        ).encode("utf-8")
    )
    return path


def _assert_refused(path: Path, updates: dict, code: str, field: str) -> None:
    before = path.read_bytes()
    result = edit_journal(path, updates)
    assert result["success"] is False, result
    assert result["error"]["code"] == code
    assert result["error"]["details"]["field"] == field
    assert path.read_bytes() == before


class TestFragmentDateValueRule:
    """``date`` is the fragment's only required field: never deleted, never bogus."""

    @pytest.mark.parametrize("value", ["", None, "2026-02-30", "not-a-date", 20260401, True])
    def test_deletion_and_invalid_values_are_refused_with_E0001(self, data_dir, value):
        path = _new_form_fragment(data_dir)
        _assert_refused(path, {"date": value}, "E0001", "date")

    def test_refusal_names_the_path_and_field(self, data_dir):
        path = _new_form_fragment(data_dir)
        result = edit_journal(path, {"date": "2026-02-30"})
        assert result["error"]["details"]["path"] == str(path)
        assert result["error"]["details"]["field"] == "date"

    @pytest.mark.parametrize(
        "value",
        [
            "2026-01-06",
            " 2026-01-06 ",
            "2026-01-06T10:30:00+08:00",
            "2026-01-06 09:15",
            "2026-01-06T10:30:00Z",
        ],
    )
    def test_valid_dates_and_datetimes_are_accepted(self, data_dir, value):
        path = _new_form_fragment(data_dir)
        result = edit_journal(path, {"date": value})
        assert result["success"] is True, result
        metadata, _body = parse_frontmatter(path.read_text(encoding="utf-8"))
        assert metadata["date"] == value


class TestFragmentLocationValueRule:
    """``location`` deletes via an empty value; otherwise a single-line string."""

    @pytest.mark.parametrize(
        "value", [{"city": "X"}, 123, True, ["Beijing"], "a\nb", "a\rb", "a\r\nb"]
    )
    def test_non_string_and_multiline_values_are_refused_with_E0001(self, data_dir, value):
        path = _new_form_fragment(data_dir)
        _assert_refused(path, {"location": value}, "E0001", "location")

    def test_empty_string_deletes_the_stored_field(self, data_dir):
        path = _new_form_fragment(data_dir, with_location=True)
        result = edit_journal(path, {"location": ""})
        assert result["success"] is True, result
        metadata, _body = parse_frontmatter(path.read_text(encoding="utf-8"))
        assert "location" not in metadata

    def test_none_deletes_the_stored_field(self, data_dir):
        path = _new_form_fragment(data_dir, with_location=True)
        result = edit_journal(path, {"location": None})
        assert result["success"] is True, result
        metadata, _body = parse_frontmatter(path.read_text(encoding="utf-8"))
        assert "location" not in metadata

    def test_whitespace_only_value_normalizes_to_a_clean_deletion(self, data_dir):
        """A whitespace-only string deletes the field instead of writing blanks."""
        path = _new_form_fragment(data_dir, with_location=True)
        result = edit_journal(path, {"location": "   "})
        assert result["success"] is True, result
        metadata, _body = parse_frontmatter(path.read_text(encoding="utf-8"))
        assert "location" not in metadata

    def test_single_line_string_is_accepted(self, data_dir):
        path = _new_form_fragment(data_dir)
        result = edit_journal(path, {"location": "Beijing, China"})
        assert result["success"] is True, result
        metadata, _body = parse_frontmatter(path.read_text(encoding="utf-8"))
        assert metadata["location"] == "Beijing, China"

    def test_the_callers_own_dict_is_never_normalized_in_place(self, data_dir):
        updates = {"location": "   "}
        path = _new_form_fragment(data_dir, with_location=True)
        result = edit_journal(path, updates)
        assert result["success"] is True, result
        assert updates == {"location": "   "}


class TestFragmentLinksValueRule:
    """``links`` deletes via an empty value; otherwise strings of single lines."""

    @pytest.mark.parametrize("value", [{"a": 1}, [123], ["ok", None], [True], "a\nb"])
    def test_invalid_types_and_multiline_items_are_refused_with_E0001(self, data_dir, value):
        path = _new_form_fragment(data_dir)
        _assert_refused(path, {"links": value}, "E0001", "links")

    @pytest.mark.parametrize("value", [None, "", []])
    def test_empty_values_delete_the_stored_field(self, data_dir, value):
        path = _new_form_fragment(data_dir, with_links=True)
        result = edit_journal(path, {"links": value})
        assert result["success"] is True, result
        metadata, _body = parse_frontmatter(path.read_text(encoding="utf-8"))
        assert "links" not in metadata

    def test_comma_separated_string_is_accepted(self, data_dir):
        path = _new_form_fragment(data_dir)
        result = edit_journal(path, {"links": "https://a.com, https://b.com"})
        assert result["success"] is True, result
        metadata, _body = parse_frontmatter(path.read_text(encoding="utf-8"))
        assert metadata["links"] == ["https://a.com", "https://b.com"]

    def test_list_of_single_line_strings_is_accepted(self, data_dir):
        path = _new_form_fragment(data_dir)
        result = edit_journal(path, {"links": ["https://a.com", "https://b.com"]})
        assert result["success"] is True, result
        metadata, _body = parse_frontmatter(path.read_text(encoding="utf-8"))
        assert metadata["links"] == ["https://a.com", "https://b.com"]


class TestFragmentScopeAlignment:
    """CLI and Python expose the exact same factual fields and incremental attachment ops."""

    def test_allowlist_is_exactly_the_cli_fragment_scope(self):
        assert _NEW_FORM_FRAGMENT_ALLOWED_EDIT_FIELDS == frozenset(
            {"location", "date", "links", "add_attachments", "remove_attachments"}
        )

    def test_attachments_is_refused_with_E0505_matching_the_cli_scope(self, data_dir):
        path = _new_form_fragment(data_dir)
        _assert_refused(path, {"attachments": ["a.png"]}, "E0505", "attachments")


class TestCliMatchesPythonScope:
    """The CLI's own flags hit the same refusals on a raw fragment."""

    def _run_cli(self, monkeypatch, captured, journal_path: Path, *flags: str) -> int:
        captured.clear()

        def _capture(payload):
            captured.append(payload)

        monkeypatch.setattr("tools.edit_journal.__main__._emit_json", _capture)
        monkeypatch.setattr(
            sys,
            "argv",
            ["edit_journal", "--journal", str(journal_path), *flags],
        )
        with pytest.raises(SystemExit) as exc_info:
            main()
        return exc_info.value.code

    def test_cli_set_date_empty_string_is_refused_with_E0001(self, data_dir, monkeypatch):
        path = _new_form_fragment(data_dir)
        before = path.read_bytes()
        captured: list = []
        code = self._run_cli(monkeypatch, captured, path, "--set-date", "")

        assert code == 1
        assert captured[0]["success"] is False
        assert captured[0]["error"]["code"] == "E0001"
        assert captured[0]["error"]["details"]["field"] == "date"
        assert path.read_bytes() == before

    def test_cli_set_weather_is_refused_with_E0505(self, data_dir, monkeypatch):
        path = _new_form_fragment(data_dir)
        before = path.read_bytes()
        captured: list = []
        code = self._run_cli(monkeypatch, captured, path, "--set-weather", "多云")

        assert code == 1
        assert captured[0]["success"] is False
        assert captured[0]["error"]["code"] == "E0505"
        assert captured[0]["error"]["details"]["field"] == "weather"
        assert path.read_bytes() == before

    def test_cli_set_location_succeeds_without_weather(self, data_dir, monkeypatch):
        path = _new_form_fragment(data_dir)
        captured: list = []
        code = self._run_cli(monkeypatch, captured, path, "--set-location", "Beijing, China")

        assert code == 0
        assert captured[0]["success"] is True
        metadata, _body = parse_frontmatter(path.read_text(encoding="utf-8"))
        assert metadata["location"] == "Beijing, China"

    def test_cli_set_links_succeeds(self, data_dir, monkeypatch):
        path = _new_form_fragment(data_dir)
        captured: list = []
        code = self._run_cli(monkeypatch, captured, path, "--set-links", "https://a.com")

        assert code == 0
        metadata, _body = parse_frontmatter(path.read_text(encoding="utf-8"))
        assert metadata["links"] == ["https://a.com"]

    def test_cli_epilog_documents_the_fragment_rule(self, capsys):
        """The help epilog names the three factual fields and the E0505 refusal."""
        original = sys.argv
        sys.argv = ["edit_journal", "--help"]
        try:
            with pytest.raises(SystemExit):
                main()
        finally:
            sys.argv = original
        out = capsys.readouterr().out
        assert "--set-location" in out and "--set-date" in out and "--set-links" in out
        assert "E0505" in out
        assert "--set-weather" in out
