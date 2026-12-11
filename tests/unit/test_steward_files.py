"""Unit tests for the steward stored form (tools/steward/files.py).

The 25-case line-grammar matrix of the contract draft, the frontmatter
problems, byte canonicalisation, the create-only publisher and the stored
revision discovery.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from tests.unit.steward_test_support import (
    EMPTY_SECTIONS,
    FAKE_SHA,
    ITEM_A,
    ITEM_B,
    SEPARATOR,
    fragment_line,
    marker_line,
    pending_line,
    pointer_line,
    steward_text,
)
from tools.steward.files import (
    BareLine,
    SEPARATOR_CHAR,
    StewardRevisionConflict,
    canonical_body,
    parse_body,
    parse_item_line,
    parse_source,
    publish_steward_revision,
    read_steward_bytes,
    read_steward_revisions,
    render_steward,
    steward_metadata,
    steward_path,
    steward_revision_path,
    verify_rendered_steward,
)


def _problems_by_line(body) -> dict[int, str]:
    return {int(problem["line"]): str(problem["kind"]) for problem in body.problems}


# ---------------------------------------------------------------------------
# The line-grammar matrix (draft §1.3, as amended by L2)
# ---------------------------------------------------------------------------


class TestItemGrammarMatrix:
    def test_case_1_fragment_triple(self):
        line = fragment_line(item_id=ITEM_A, text="今天开始散步。", quote="今天开始散步。")
        parsed = parse_item_line(line, "about", 7)
        assert isinstance(parsed.source, dict)
        assert parsed.source == {
            "kind": "fragment",
            "fragment_id": parsed.source["fragment_id"],
            "sha256": FAKE_SHA,
            "quote": "今天开始散步。",
        }
        assert parsed.text == "今天开始散步。"

    def test_case_2_pending_form_parses(self):
        parsed = parse_item_line(pending_line(item_id=ITEM_A), "about", 7)
        assert parsed.source["kind"] == "pending"
        assert parsed.source["fragment_id"] == parsed.source["fragment_id"]
        assert parsed.source["quote"] == "每周三去图书馆。"

    def test_case_3_inferred(self):
        parsed = parse_item_line(marker_line(item_id=ITEM_A, text="用户在意睡眠。"), "about", 7)
        assert parsed.source == {"kind": "inferred"}

    def test_case_4_hand(self):
        parsed = parse_item_line(
            marker_line(item_id=ITEM_A, text="手写的一行", marker="hand"), "about", 7
        )
        assert parsed.source == {"kind": "hand"}

    def test_case_5_pointer(self):
        parsed = parse_item_line(pointer_line(item_id=ITEM_A, target_id="b2c3d4e5"), "watch", 7)
        assert parsed.source == {"kind": "pointer", "target_id": "b2c3d4e5"}

    def test_case_6_quote_may_contain_the_separator(self):
        line = fragment_line(item_id=ITEM_A, quote=f"他说{SEPARATOR}了")
        parsed = parse_item_line(line, "about", 7)
        assert parsed.source["quote"] == f"他说{SEPARATOR}了"

    def test_case_7_quote_may_contain_arrow_and_brackets(self):
        line = fragment_line(item_id=ITEM_A, quote="引文→〔〕")
        parsed = parse_item_line(line, "about", 7)
        assert parsed.source["quote"] == "引文→〔〕"

    def test_case_8_text_separator_run_is_a_named_problem(self):
        line = f"- {ITEM_A} 文本{SEPARATOR}里也有{SEPARATOR}inferred"
        problem = parse_item_line(line, "about", 7)
        assert problem["kind"] == "separator_in_text"
        assert problem["line"] == 7

    def test_case_9_id_shaped_head_without_source_is_a_bare_line(self):
        # Correction 4: a hand-written line that merely starts with 8 hex
        # characters (or a valid-shaped id with no source at all) is a bare
        # line, not a broken item.
        for line in (
            f"- {ITEM_A} 没写来源的一行",
            "- 20261215 dentist follow-up",
            "- deadbeef",
        ):
            parsed = parse_item_line(line, "about", 7)
            assert isinstance(parsed, BareLine), line
            assert parsed.text == line[2:]
            assert parsed.line == 7

    def test_case_9b_separator_but_broken_source_stays_a_named_problem(self):
        problem = parse_item_line(f"- {ITEM_A} 文本 ⤷ 5bad8594 ⤷ inferred", "about", 7)
        assert problem["kind"] == "bad_source"

    def test_case_10_stray_line_in_item_section(self):
        body = parse_body("## about\n不是列表行\n", first_line=6)
        assert _problems_by_line(body)[7] == "stray_line"

    def test_case_11_uppercase_id(self):
        problem = parse_item_line("- Z1B2C3D4 大写 id ⤷ inferred", "about", 7)
        assert problem["kind"] == "bad_item_id"

    def test_case_12_seven_char_id(self):
        problem = parse_item_line("- a1b2c3d 只有7位 ⤷ inferred", "about", 7)
        assert problem["kind"] == "bad_item_id"

    def test_case_13_uppercase_fragment_id_is_bad_source(self):
        line = f"- {ITEM_A} 文本 ⤷ ABCDEF12{'0' * 24} ⤷ {FAKE_SHA} ⤷ q"
        problem = parse_item_line(line, "about", 7)
        assert problem["kind"] == "bad_source"

    def test_case_14_short_fragment_id_is_bad_source(self):
        line = f"- {ITEM_A} 文本 ⤷ 5bad8594 ⤷ inferred"
        problem = parse_item_line(line, "about", 7)
        assert problem["kind"] == "bad_source"

    def test_case_15_63_char_sha_is_bad_source(self):
        line = f"- {ITEM_A} 文本 ⤷ {'a' * 32} ⤷ {'b' * 63} ⤷ q"
        problem = parse_item_line(line, "about", 7)
        assert problem["kind"] == "bad_source"

    def test_case_16_empty_quote_is_bad_source(self):
        line = f"- {ITEM_A} 空引文 ⤷ {'a' * 32} ⤷ {FAKE_SHA} ⤷ ".rstrip() + ""
        problem = parse_item_line(line.rstrip(), "about", 7)
        assert problem["kind"] == "bad_source"

    def test_case_17_pending_with_empty_quote_is_bad_source(self):
        line = f"- {ITEM_A} 空占位 ⤷ {'a' * 32} ⤷ - ⤷ ".rstrip()
        problem = parse_item_line(line, "about", 7)
        assert problem["kind"] == "bad_source"

    def test_case_18_arrow_at_text_start_is_prose(self):
        parsed = parse_item_line(f"- {ITEM_A} →b2c3d4e5 是文本的开头 ⤷ inferred", "about", 7)
        assert parsed.text == "→b2c3d4e5 是文本的开头"
        assert parsed.source == {"kind": "inferred"}

    def test_case_19_indented_item_is_a_named_problem(self):
        problem = parse_item_line("-   a1b2c3d4 缩进 ⤷ inferred", "about", 7)
        assert problem["kind"] == "bad_item_id"

    def test_case_20_double_space_kept_verbatim(self):
        parsed = parse_item_line(f"- {ITEM_A} 双空格  开头 ⤷ inferred", "about", 7)
        assert parsed.text == "双空格  开头"

    def test_case_21_trailing_whitespace_stripped_before_parse(self):
        # parse_body right-strips every line before handing it here; emulating
        # that with rstrip keeps the case byte-faithful.
        parsed = parse_item_line(f"- {ITEM_A} 尾随空格 ⤷ inferred   ".rstrip(), "about", 7)
        assert parsed.text == "尾随空格"

    def test_case_22_quote_terminal_space_is_trimmed(self):
        line = f"- {ITEM_A} 引文 ⤷ {'a' * 32} ⤷ {FAKE_SHA} ⤷ 引文尾随空格 "
        parsed = parse_item_line(line.rstrip(), "about", 7)
        assert parsed.source["quote"] == "引文尾随空格"

    def test_case_23_empty_text_item(self):
        parsed = parse_item_line(f"- {ITEM_A} ⤷ inferred", "about", 7)
        assert parsed.text == ""
        assert parsed.source == {"kind": "inferred"}

    def test_case_24_glued_separator_in_text_is_a_named_problem(self):
        line = f"- {ITEM_A} 文本⤷{'a' * 32} ⤷ {FAKE_SHA} ⤷ q"
        problem = parse_item_line(line, "about", 7)
        assert problem["kind"] == "separator_in_text"

    def test_bare_line_has_no_id_and_no_source(self):
        parsed = parse_item_line("- some text", "about", 7)
        assert isinstance(parsed, BareLine)
        assert parsed.text == "some text"
        assert parsed.section == "about"
        assert parsed.line == 7

    def test_separator_char_alone_in_text_is_refused(self):
        parsed = parse_item_line(f"- {ITEM_A} a{SEPARATOR_CHAR}b ⤷ inferred", "about", 7)
        assert parsed["kind"] == "separator_in_text"

    def test_unknown_single_token_source_is_bad_source(self):
        source, problem = parse_source("maybe_someday")
        assert source is None
        assert problem == "bad_source"


# ---------------------------------------------------------------------------
# Body grammar: sections, persona prose, bare lines (L2)
# ---------------------------------------------------------------------------


class TestBodyGrammar:
    def test_five_sections_in_order_parse_clean(self):
        text = steward_text(
            about=(fragment_line(item_id=ITEM_A),),
            watch=(pointer_line(item_id=ITEM_B, target_id=ITEM_A),),
            rules=(marker_line(item_id="a6b7c8d9", text="先引用再整理。"),),
            open_section=(marker_line(item_id="b7c8d9e0", text="散步小结。"),),
        )
        body = parse_body(text, first_line=7)
        assert body.problems == ()
        assert [item.id for item in body.items] == [
            ITEM_A,
            "b2c3d4e5",
            "a6b7c8d9",
            "b7c8d9e0",
        ]

    def test_persona_minus_line_is_prose_not_an_item(self):
        body = parse_body(
            "## persona\n- 这不是条目，是普通散文\n\n## about\n## watch\n## rules\n## open\n",
            first_line=1,
        )
        assert body.problems == ()
        assert body.persona_lines == ("- 这不是条目，是普通散文",)
        assert body.items == ()

    def test_bare_lines_are_valid_stored_grammar(self):
        body = parse_body(
            "## persona\n\n## about\n- 用户手写的一行\n- "
            + ITEM_A
            + " 正式条目 ⤷ inferred\n## watch\n## rules\n## open\n",
            first_line=1,
        )
        assert body.problems == ()
        assert [bare.text for bare in body.bare_lines] == ["用户手写的一行"]
        assert len(body.items) == 1

    def test_duplicate_and_out_of_order_sections_are_problems(self):
        text = "## about\n## about\n## persona\n## watch\n## rules\n## open\n"
        kinds = [problem["kind"] for problem in parse_body(text, first_line=1).problems]
        assert "duplicate_section" in kinds
        assert "section_order" in kinds

    def test_missing_section_is_a_problem(self):
        body = parse_body("## persona\n\n## about\n## watch\n## rules\n", first_line=1)
        kinds = [problem["kind"] for problem in body.problems]
        assert kinds == ["missing_section"]
        assert body.problems[0]["detail"] == "open"

    def test_line_numbers_are_whole_file(self):
        text = (
            "---\nschema_version: 1\nrevision: 1\nwritten_at: x\n---\n\n"
            "## persona\n\n## about\n坏行\n## watch\n## rules\n## open\n"
        )
        body = parse_body(text.split("---\n\n", 1)[1], first_line=7)
        assert _problems_by_line(body)[10] == "stray_line"


# ---------------------------------------------------------------------------
# Stored file reading: frontmatter, BOM, CRLF, verification
# ---------------------------------------------------------------------------


def _rendered_bytes(body_text: str, *, revision: int = 1) -> bytes:
    from tools.steward.files import steward_body_region

    metadata = steward_metadata(
        revision=revision,
        written_at="2026-12-11T09:30:00+08:00",
        body_region=steward_body_region(body_text),
    )
    return render_steward(metadata, body_text)


class TestReadStewardBytes:
    def test_canonical_file_reads_clean_and_verifies(self):
        raw = _rendered_bytes(EMPTY_SECTIONS, revision=3)
        file = read_steward_bytes(raw, steward_path())
        assert file.problems == ()
        assert file.revision == 3
        assert file.written_bytes_verified is True
        assert file.has_bom is False
        assert file.crlf is False
        assert file.line_count == len(raw.decode("utf-8").splitlines())

    def test_bom_is_tolerated_reported_and_body_region_intact(self):
        raw = b"\xef\xbb\xbf" + _rendered_bytes(EMPTY_SECTIONS)
        file = read_steward_bytes(raw, steward_path())
        assert file.has_bom is True
        assert file.structure_valid  # BOM alone is not a grammar problem
        # body_sha256 covers the body region; a BOM sits in the block, so the
        # body-region fact still verifies (the whole-file sha changed, and the
        # sha precondition of `steward write` catches it there).
        assert file.written_bytes_verified is True

    def test_crlf_is_tolerated_reported_and_unverified(self):
        raw = _rendered_bytes(EMPTY_SECTIONS).replace(b"\n", b"\r\n")
        file = read_steward_bytes(raw, steward_path())
        assert file.crlf is True
        assert file.structure_valid
        assert file.written_bytes_verified is False

    def test_not_utf8_is_one_named_problem(self):
        file = read_steward_bytes(b"\xff\xfe\x00bad", steward_path())
        assert [problem["kind"] for problem in file.problems] == ["unreadable_file"]
        assert file.written_bytes_verified is None

    def test_non_integer_revision_is_an_ordinary_grammar_problem(self):
        raw = _rendered_bytes(EMPTY_SECTIONS, revision=2).replace(
            b"revision: 2", b"revision: not-a-number"
        )
        file = read_steward_bytes(raw, steward_path())
        assert [problem["kind"] for problem in file.problems] == ["bad_revision"]
        # The body region is intact, so the integrity fact still verifies.
        assert file.written_bytes_verified is True

    def test_hand_bumped_integer_revision_reads_clean(self):
        # L1: a hand-edited revision number never blocks reading; the write
        # takes max(live, highest stored) + 1.
        raw = _rendered_bytes(EMPTY_SECTIONS, revision=2).replace(b"revision: 2", b"revision: 99")
        file = read_steward_bytes(raw, steward_path())
        assert file.problems == ()
        assert file.revision == 99

    def test_unknown_frontmatter_key_is_a_grammar_problem(self):
        raw = _rendered_bytes(EMPTY_SECTIONS).replace(b"written_at:", b"written_by: x\nwritten_at:")
        file = read_steward_bytes(raw, steward_path())
        assert any(problem["kind"] == "unexpected_field" for problem in file.problems)

    def test_pending_sha_in_a_stored_file_is_a_named_problem(self):
        body = steward_text(about=(pending_line(item_id=ITEM_A),))
        raw = _rendered_bytes(body)
        file = read_steward_bytes(raw, steward_path())
        assert [problem["kind"] for problem in file.problems] == ["pending_sha"]
        assert len(file.body.items) == 1  # the item itself still parses


# ---------------------------------------------------------------------------
# Render + round-trip self-check
# ---------------------------------------------------------------------------


class TestRender:
    def test_rendered_bytes_are_canonical(self):
        body = (
            "## persona\n\n## about\n- " + ITEM_A + " 条目 ⤷ inferred\n"
            "## watch\n## rules\n## open\n"
        )
        raw = _rendered_bytes(body)
        text = raw.decode("utf-8")
        assert raw.startswith(b"---\n")
        assert raw.endswith(b"\n")
        assert "\r" not in text
        assert not text.endswith("\n\n")
        assert verify_rendered_steward(raw, _metadata_of(raw)) is None

    def test_tampered_body_region_fails_the_self_check(self):
        raw = _rendered_bytes(EMPTY_SECTIONS)
        tampered = raw.replace(b"## open", b"## open ")
        assert verify_rendered_steward(tampered, _metadata_of(raw)) is not None

    def test_canonical_body_strips_blank_edges_and_trailing_spaces(self):
        # Interior blank lines stay (they are valid, ignored section content);
        # only the blank edges and trailing whitespace are canonicalised away.
        assert canonical_body("\n\n## about  \n\ntext  \n\n\n") == "## about\n\ntext"
        assert canonical_body("  \n\n## about\n") == "## about"


def _metadata_of(raw: bytes) -> dict:
    from tools.lib.frontmatter import parse_frontmatter

    metadata, _body = parse_frontmatter(raw.decode("utf-8"))
    return metadata


# ---------------------------------------------------------------------------
# Publisher + stored revision discovery
# ---------------------------------------------------------------------------


class TestPublisher:
    def test_publish_is_create_only_and_reuses_identical_bytes(
        self, isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(isolated_data_dir))
        previous = b"previous bytes"
        published = publish_steward_revision(previous, 1)
        assert published == steward_revision_path(1)
        assert published.read_bytes() == previous
        # A crash-after-publish retry reuses the byte-identical target.
        assert publish_steward_revision(previous, 1) == published
        # Different bytes at the taken primary name publish under the
        # sha-suffixed name — a name collision never blocks a write (L1).
        other = b"other bytes"
        import hashlib

        suffixed = publish_steward_revision(other, 1)
        digest = hashlib.sha256(other).hexdigest()[:12]
        assert suffixed.name == f"alfred.rev1.{digest}.md"
        assert suffixed.read_bytes() == other
        assert published.read_bytes() == previous  # the primary is untouched
        # Identical retry reuses the suffixed target.
        assert publish_steward_revision(other, 1) == suffixed
        # Only a hand-crafted file at even the suffixed name with different
        # bytes is a conflict (the one remaining cause, named and tested).
        third = b"third bytes"
        third_digest = hashlib.sha256(third).hexdigest()[:12]
        third_path = suffixed.parent / f"alfred.rev1.{third_digest}.md"
        third_path.write_bytes(b"someone else's bytes")
        with pytest.raises(StewardRevisionConflict):
            publish_steward_revision(third, 1)
        assert third_path.read_bytes() == b"someone else's bytes"

    def test_suffixed_revision_names_are_listed(
        self, isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(isolated_data_dir))
        revision_dir = isolated_data_dir / ".revisions"
        revision_dir.mkdir(parents=True)
        raw = _rendered_bytes(EMPTY_SECTIONS, revision=3)
        (revision_dir / "alfred.rev3.md").write_bytes(raw)
        (revision_dir / "alfred.rev1.abc123def456.md").write_bytes(raw)
        (revision_dir / "alfred.rev9.zzz.md").write_bytes(raw)  # odd name, valid content
        # Discovery is by frontmatter under the shared glob: all three parse
        # as steward files with revision >= 1, so all three are listed — the
        # shared name pattern only feeds the mismatch check.
        found = read_steward_revisions()
        assert sorted(record.path.name for record in found) == [
            "alfred.rev1.abc123def456.md",
            "alfred.rev3.md",
            "alfred.rev9.zzz.md",
        ]

    def test_discovery_by_frontmatter_never_by_name(
        self, isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(isolated_data_dir))
        revision_dir = isolated_data_dir / ".revisions"
        revision_dir.mkdir(parents=True)
        raw = _rendered_bytes(EMPTY_SECTIONS, revision=7)
        (revision_dir / "alfred.rev3.md").write_bytes(raw)  # name says 3, file says 7
        found = read_steward_revisions()
        assert [record.revision for record in found] == [7]
        assert any(problem["kind"] == "revision_name_mismatch" for problem in found[0].problems)

    def test_non_steward_files_are_not_listed(
        self, isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(isolated_data_dir))
        revision_dir = isolated_data_dir / ".revisions"
        revision_dir.mkdir(parents=True)
        (revision_dir / "alfred.rev1.md").write_bytes(b"not a steward file")
        (revision_dir / "notes.txt").write_bytes(b"ignored")
        (revision_dir / ".steward-abc.tmp").write_bytes(b"staging temp")
        assert read_steward_revisions() == []

    def test_duplicate_revision_numbers_are_both_listed(
        self, isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(isolated_data_dir))
        revision_dir = isolated_data_dir / ".revisions"
        revision_dir.mkdir(parents=True)
        raw_a = _rendered_bytes(EMPTY_SECTIONS, revision=1)
        raw_b = _rendered_bytes(
            "## persona\n\n## about\n- f6a7b8c9 不同的内容 ⤷ inferred\n"
            "## watch\n## rules\n## open\n",
            revision=1,
        )
        assert raw_a != raw_b
        (revision_dir / "alfred.rev1.md").write_bytes(raw_a)
        (revision_dir / "alfred.rev1 (copy).md").write_bytes(raw_b)
        found = read_steward_revisions()
        assert [record.revision for record in found] == [1, 1]
        assert hashlib.sha256(raw_a).hexdigest() != hashlib.sha256(raw_b).hexdigest()
