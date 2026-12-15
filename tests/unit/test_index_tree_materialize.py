from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest
import yaml


def _write_journal(data_dir: Path) -> Path:
    journal = data_dir / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
    journal.parent.mkdir(parents=True, exist_ok=True)
    journal.write_text(
        "\n".join(
            [
                "---",
                'title: "Fallback Work"',
                "date: 2026-03-14",
                'tags: ["fallback"]',
                "---",
                "",
                "# Fallback Work",
                "",
                "fallback body",
            ]
        ),
        encoding="utf-8",
    )
    return journal


def _write_journal_with_frontmatter(
    data_dir: Path,
    *,
    date: str,
    title: str,
    extra_frontmatter: str,
    seq: str = "001",
) -> Path:
    year, month, _day = date.split("-")
    journal = data_dir / "Journals" / year / month / f"life-index_{date}_{seq}.md"
    journal.parent.mkdir(parents=True, exist_ok=True)
    journal.write_text(
        "\n".join(
            [
                "---",
                f'title: "{title}"',
                f"date: {date}",
                *extra_frontmatter.rstrip().splitlines(),
                "---",
                "",
                f"# {title}",
                "",
                "fixture body",
            ]
        ),
        encoding="utf-8",
    )
    return journal


def test_ensure_payload_falls_back_to_journals_when_refresh_fails(tmp_path, monkeypatch):
    from tools.index_tree import materialize

    data_dir = tmp_path / "Life-Index"
    journal = _write_journal(data_dir)
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))

    def _fail_refresh(*args, **kwargs):
        raise RuntimeError("simulated refresh failure")

    monkeypatch.setattr(materialize, "build_materialize_payload", _fail_refresh)

    payload = materialize.build_ensure_payload(date_from="2026-03", date_to="2026-03")

    assert payload["source"] == "journals"
    assert payload["fallback"]["used"] is True
    assert "simulated refresh failure" in payload["fallback"]["reason"]
    assert payload["entry_count"] == 1
    assert payload["entries"][0]["path"] == journal.relative_to(data_dir).as_posix()


def test_ensure_payload_reports_freshness_after_successful_refresh(tmp_path, monkeypatch):
    from tools.index_tree import materialize

    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    _write_journal(data_dir)

    payload = materialize.build_ensure_payload(date_from="2026-03", date_to="2026-03")

    assert payload["source"] == "index-b"
    assert payload["freshness_before"]["fresh"] is False
    assert payload["freshness"]["fresh"] is True
    assert payload["fallback"]["used"] is False


def test_materialize_canonicalizes_entity_graph_aliases_and_records_hash(
    tmp_path: Path, monkeypatch
) -> None:
    from tools.index_tree import materialize

    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    _write_journal_with_frontmatter(
        data_dir,
        date="2026-03-14",
        title="Alias Project A",
        extra_frontmatter='project: "Life-Index"',
    )
    _write_journal_with_frontmatter(
        data_dir,
        date="2026-03-15",
        title="Alias Project B",
        extra_frontmatter='project: "Life Index 2.0"',
    )
    (data_dir / "entity_graph.yaml").write_text(
        yaml.safe_dump(
            {
                "entities": [
                    {
                        "id": "project-life-index",
                        "type": "project",
                        "primary_name": "Life Index",
                        "aliases": ["Life-Index", "Life Index 2.0"],
                    }
                ]
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    payload = materialize.build_materialize_payload(date_from="2026-03", date_to="2026-03")

    month_doc = data_dir / ".life-index" / "index-b" / "Journals" / "2026" / "03" / "index.md"
    manifest = json.loads(
        (data_dir / ".life-index" / "index-b" / "manifest.json").read_text(encoding="utf-8")
    )
    scope = manifest["scopes"]["month:2026-03"]
    assert payload["canonicalization"]["status"] == "active"
    assert scope["canonicalization_hash"]
    assert "| Life Index | 2 |" in month_doc.read_text(encoding="utf-8")
    assert "| Life-Index |" not in month_doc.read_text(encoding="utf-8")
    assert "| Life Index 2.0 |" not in month_doc.read_text(encoding="utf-8")


def test_freshness_marks_scope_stale_when_canonicalization_hash_changes(
    tmp_path: Path, monkeypatch
) -> None:
    from tools.index_tree import materialize

    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    _write_journal_with_frontmatter(
        data_dir,
        date="2026-03-14",
        title="Alias Project",
        extra_frontmatter='project: "Life-Index"',
    )
    (data_dir / "entity_graph.yaml").write_text(
        yaml.safe_dump({"entities": []}, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    materialize.build_materialize_payload(date_from="2026-03", date_to="2026-03")

    (data_dir / "entity_graph.yaml").write_text(
        yaml.safe_dump(
            {
                "entities": [
                    {
                        "id": "project-life-index",
                        "type": "project",
                        "primary_name": "Life Index",
                        "aliases": ["Life-Index"],
                    }
                ]
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    payload = materialize.build_freshness_payload(date_from="2026-03", date_to="2026-03")

    assert payload["fresh"] is False
    assert payload["reasons"]["month:2026-03"] == "canonicalization_hash_mismatch"


# The one date rule for the index-b entry table: a fragment whose frontmatter
# date is missing or malformed is still collected in range and its Entry
# Pointers row shows the day the shared rule gives (file-name day for the
# first three shapes), never the malformed text.
INDEX_B_DATE_SHAPES: dict[str, bytes] = {
    "no_frontmatter": b"no-frontmatter shape body\n",
    "date_digit_run_on": b"---\ntitle: Digit Run On\ndate: 20260311\n---\n\nbody\n",
    "date_list": b"---\ntitle: List Date\ndate: [2026]\n---\n\nbody\n",
    "date_tz_datetime": (
        b"---\ntitle: Tz Datetime\ndate: 2026-03-11T19:43:02+08:00\n---\n\nbody\n"
    ),
}

# The label each shape's row shows: the verbatim title, or (for the file with
# no frontmatter block, whose scan body is empty) the file stem.
INDEX_B_SHAPE_LABELS: dict[str, str] = {
    "no_frontmatter": "{stem}",
    "date_digit_run_on": "Digit Run On",
    "date_list": "List Date",
    "date_tz_datetime": "Tz Datetime",
}


def _write_index_b_shapes(data_dir: Path) -> None:
    month_dir = data_dir / "Journals" / "2026" / "03"
    month_dir.mkdir(parents=True, exist_ok=True)
    for seq, (_shape, payload) in enumerate(sorted(INDEX_B_DATE_SHAPES.items()), start=1):
        (month_dir / f"life-index_2026-03-11_{seq:03d}.md").write_bytes(payload)


@pytest.mark.parametrize("shape", sorted(INDEX_B_DATE_SHAPES))
def test_index_b_entry_table_dates_each_shape_by_the_shared_rule(tmp_path, monkeypatch, shape):
    from tools.index_tree import materialize

    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    _write_index_b_shapes(data_dir)

    payload = materialize.build_materialize_payload(date_from="2026-03", date_to="2026-03")

    assert payload["entry_count"] == 4, shape
    month_doc = data_dir / ".life-index" / "index-b" / "Journals" / "2026" / "03" / "index.md"
    content = month_doc.read_text(encoding="utf-8")
    seq = sorted(INDEX_B_DATE_SHAPES).index(shape) + 1
    stem = f"life-index_2026-03-11_{seq:03d}"
    label = INDEX_B_SHAPE_LABELS[shape].format(stem=stem)
    assert f"| 2026-03-11 | {label} | Journals/2026/03/{stem}.md |" in content, shape


def test_date_range_read_includes_malformed_date_by_filename_day(tmp_path, monkeypatch):
    from tools.index_tree import materialize

    data_dir = tmp_path / "Life-Index"
    month_dir = data_dir / "Journals" / "2026" / "03"
    month_dir.mkdir(parents=True)
    (month_dir / "life-index_2026-03-11_001.md").write_bytes(
        INDEX_B_DATE_SHAPES["date_digit_run_on"]
    )
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))

    def _fail_refresh(*args, **kwargs):
        raise RuntimeError("simulated refresh failure")

    monkeypatch.setattr(materialize, "build_materialize_payload", _fail_refresh)

    payload = materialize.build_ensure_payload(date_from="2026-03", date_to="2026-03")

    assert payload["source"] == "journals"
    assert payload["entry_count"] == 1
    assert payload["entries"][0]["date"] == "2026-03-11"


# ---------------------------------------------------------------------------
# M3 Slice B: current valid day-digest projection into Index B (C3/D3)
# ---------------------------------------------------------------------------

VALID_DIGEST_ID = "5bad8594aa11bb22cc33dd44ee55ff66"
INPUT_ID = "0123456789abcdef0123456789abcdef"


def _write_digest(
    data_dir: Path,
    *,
    day: str,
    fragment_count: int = 1,
    fragment_dates: list[str] | None = None,
    descriptive: str = 'title: "Day story"\ntopic: ["work"]\ntags: ["dental"]\npeople: ["Alice"]',
    body: str = "The digest narrative mentions zebrafinch.",
) -> Path:
    """A well-formed day digest with valid stored input triples."""
    year, month, _day = day.split("-")
    month_dir = data_dir / "Journals" / year / month
    month_dir.mkdir(parents=True, exist_ok=True)
    dates = fragment_dates if fragment_dates is not None else [day] * fragment_count
    inputs = []
    for index, fragment_day in enumerate(dates[:fragment_count], start=1):
        fragment = month_dir / f"life-index_{fragment_day}_{index:03d}.md"
        fragment.parent.mkdir(parents=True, exist_ok=True)
        fragment.write_text(
            f"---\ntitle: Raw {index}\ndate: {fragment_day}\n---\n\nbody {index}\n",
            encoding="utf-8",
        )
        sha = hashlib.sha256(fragment.read_bytes()).hexdigest()
        inputs.append(
            "{id: %s, path: Journals/%s/%s/life-index_%s_%03d.md, sha256: %s}"
            % (INPUT_ID, fragment_day[:4], fragment_day[5:7], fragment_day, index, sha)
        )
    path = month_dir / f"digest_{day}.md"
    lines = [
        "---",
        "schema_version: 3",
        'kind: "digest"',
        'level: "day"',
        f'id: "{VALID_DIGEST_ID}"',
        "revision: 1",
        f"date: {day}",
        'day_boundary: "00:00"',
        "inputs:",
        *(f"  - {item}" for item in inputs),
        "written_by: {persona: host-agent}",
        'written_at: "2026-04-02T08:00:00+08:00"',
        *descriptive.rstrip().splitlines(),
        "---",
        "",
        body,
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _manifest_scope(data_dir: Path, key: str) -> dict:
    manifest = json.loads(
        (data_dir / ".life-index" / "index-b" / "manifest.json").read_text(encoding="utf-8")
    )
    return manifest["scopes"][key]


def _month_doc_text(data_dir: Path, year: str, month: str) -> str:
    path = data_dir / ".life-index" / "index-b" / "Journals" / year / month / "index.md"
    return path.read_text(encoding="utf-8")


def test_case_c_write_journal_only_month_counts(tmp_path, monkeypatch) -> None:
    """Case C: one structured write journal, no digest -> (1, 0, 1)."""
    from tools.index_tree import materialize

    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    month_dir = data_dir / "Journals" / "2026" / "04"
    month_dir.mkdir(parents=True, exist_ok=True)
    (month_dir / "life-index_2026-04-01_001.md").write_text(
        "---\ntitle: Structured\ndate: 2026-04-01\ntopic: [work]\n---\n\nbody\n",
        encoding="utf-8",
    )

    payload = materialize.build_materialize_payload(date_from="2026-04", date_to="2026-04")

    assert (payload["entry_count"], payload["digest_count"], payload["day_count"]) == (1, 0, 1)
    scope = _manifest_scope(data_dir, "month:2026-04")
    assert (scope["entry_count"], scope["digest_count"], scope["day_count"]) == (1, 0, 1)


def test_digest_counts_cases_a_b_d_across_docs_and_manifest(tmp_path, monkeypatch) -> None:
    """Cases A/B/D: entry_count never inflated by digests; day_count unions dates."""
    from tools.index_tree import materialize

    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))

    # Case A: 2 raw fragments + 1 digest on 2026-04-01 -> (2, 1, 1).
    _write_digest(
        data_dir, day="2026-04-01", fragment_count=2, fragment_dates=["2026-04-01", "2026-04-01"]
    )

    # Case D: 1 raw fragment, no digest, on 2026-05-02 -> (1, 0, 1).
    may_dir = data_dir / "Journals" / "2026" / "05"
    may_dir.mkdir(parents=True, exist_ok=True)
    (may_dir / "life-index_2026-05-02_001.md").write_text(
        "---\ntitle: Raw May\ndate: 2026-05-02\n---\n\nbody\n", encoding="utf-8"
    )

    payload = materialize.build_materialize_payload(date_from="2026-04", date_to="2026-05")
    assert (payload["entry_count"], payload["digest_count"], payload["day_count"]) == (3, 1, 2)
    assert payload["digest_skipped"] == []

    april = _manifest_scope(data_dir, "month:2026-04")
    assert (april["entry_count"], april["digest_count"], april["day_count"]) == (2, 1, 1)
    may = _manifest_scope(data_dir, "month:2026-05")
    assert (may["entry_count"], may["digest_count"], may["day_count"]) == (1, 0, 1)
    year_scope = _manifest_scope(data_dir, "year:2026")
    assert (year_scope["entry_count"], year_scope["digest_count"], year_scope["day_count"]) == (
        3,
        1,
        2,
    )
    root_scope = _manifest_scope(data_dir, "root")
    assert (root_scope["entry_count"], root_scope["digest_count"], root_scope["day_count"]) == (
        3,
        1,
        2,
    )

    month_doc = _month_doc_text(data_dir, "2026", "04")
    assert "digest_count: 1" in month_doc
    assert "day_count: 1" in month_doc
    assert "## Digest Pointers" in month_doc
    assert "| 2026-04-01 | Day story | Journals/2026/04/digest_2026-04-01.md | 2 |" in month_doc
    assert "## Digest Facets" in month_doc
    assert "| dental | 1 |" in month_doc
    # Entry pointers stay fragment-only: no digest path above Digest Pointers.
    assert "digest_2026-04-01.md" not in month_doc.split("## Digest Pointers")[0]


def test_digest_create_rewrite_delete_invalidates_freshness(tmp_path, monkeypatch) -> None:
    """Digest create, pure-metadata rewrite and delete each change _source_hash."""
    from tools.index_tree import materialize

    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    _write_journal(data_dir)
    digest = _write_digest(data_dir, day="2026-03-14")

    materialize.build_materialize_payload(date_from="2026-03", date_to="2026-03")
    fresh = materialize.build_freshness_payload(date_from="2026-03", date_to="2026-03")
    assert fresh["fresh"] is True

    # Pure metadata rewrite: same body, new revision bytes.
    digest.write_text(
        digest.read_text(encoding="utf-8").replace("revision: 1", "revision: 2"),
        encoding="utf-8",
    )
    stale = materialize.build_freshness_payload(date_from="2026-03", date_to="2026-03")
    assert stale["fresh"] is False
    assert stale["reasons"]["month:2026-03"] == "source_hash_mismatch"

    materialize.build_materialize_payload(date_from="2026-03", date_to="2026-03")
    digest.unlink()
    deleted = materialize.build_freshness_payload(date_from="2026-03", date_to="2026-03")
    assert deleted["fresh"] is False


def test_old_manifest_schema_version_stales_every_scope(tmp_path, monkeypatch) -> None:
    """An m31...v0 manifest rebuilds cleanly once via schema_version_mismatch."""
    from tools.index_tree import materialize

    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    _write_journal(data_dir)
    materialize.build_materialize_payload(date_from="2026-03", date_to="2026-03")
    manifest_path = data_dir / ".life-index" / "index-b" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["schema_version"] = "m31.index_tree.index_b.manifest.v0"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    stale = materialize.build_freshness_payload(date_from="2026-03", date_to="2026-03")
    assert stale["fresh"] is False
    assert stale["reasons"]["month:2026-03"] == "schema_version_mismatch"

    materialize.build_materialize_payload(date_from="2026-03", date_to="2026-03")
    refreshed = materialize.build_freshness_payload(date_from="2026-03", date_to="2026-03")
    assert refreshed["fresh"] is True


def test_non_admitted_digests_are_skipped_and_never_projected(tmp_path, monkeypatch) -> None:
    """Misplaced, duplicate, invalid-day, malformed digests land in digest_skipped."""
    from tools.index_tree import materialize

    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    _write_journal(data_dir)
    admitted = _write_digest(data_dir, day="2026-03-14")

    # Misplaced: a second digest file for the same day in a foreign month.
    wrong_month = data_dir / "Journals" / "2026" / "05"
    wrong_month.mkdir(parents=True, exist_ok=True)
    (wrong_month / "digest_2026-03-14.md").write_text("---\n---\n\nx\n", encoding="utf-8")
    # Invalid filename day: not a real calendar date.
    (data_dir / "Journals" / "2026" / "03" / "digest_2026-02-30.md").write_text(
        "---\n---\n\nx\n", encoding="utf-8"
    )
    # Malformed: valid name and place but frontmatter problems non-empty.
    (data_dir / "Journals" / "2026" / "03" / "digest_2026-03-20.md").write_text(
        "---\nkind: digest\n---\n\nx\n", encoding="utf-8"
    )

    payload = materialize.build_materialize_payload(date_from="2026-03", date_to="2026-03")

    by_path = {record["path"]: record["reason"] for record in payload["digest_skipped"]}
    assert by_path["Journals/2026/05/digest_2026-03-14.md"] == "misplaced_digest"
    assert by_path["Journals/2026/03/digest_2026-03-14.md"] == "duplicate_day_digest"
    assert by_path["Journals/2026/03/digest_2026-02-30.md"] == "invalid_filename_date"
    assert by_path["Journals/2026/03/digest_2026-03-20.md"] == "invalid_digest"

    month_doc = _month_doc_text(data_dir, "2026", "03")
    # The conflicted day (canonical + misplaced duplicate) projects nothing:
    # neither file is picked, exactly like `digest write` refusing the day.
    assert "digest_2026-03-14.md" not in month_doc
    assert "digest_2026-02-30" not in month_doc
    assert "digest_2026-03-20" not in month_doc
    assert _manifest_scope(data_dir, "month:2026-03")["digest_count"] == 0
    assert admitted.exists()


def test_legacy_ten_field_digest_projects_with_body_label_and_no_facets(
    tmp_path, monkeypatch
) -> None:
    """A legacy 10-field digest is admitted: label from body, zero facet values."""
    from tools.index_tree import materialize

    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    fragment = data_dir / "Journals" / "2026" / "03" / "life-index_2026-03-14_001.md"
    fragment.parent.mkdir(parents=True, exist_ok=True)
    fragment.write_text("---\ntitle: Raw\ndate: 2026-03-14\n---\n\nbody\n", encoding="utf-8")
    sha = hashlib.sha256(fragment.read_bytes()).hexdigest()
    input_line = "  - {id: %s, path: Journals/2026/03/life-index_2026-03-14_001.md, sha256: %s}" % (
        INPUT_ID,
        sha,
    )
    (data_dir / "Journals" / "2026" / "03" / "digest_2026-03-14.md").write_text(
        "\n".join(
            [
                "---",
                "schema_version: 3",
                'kind: "digest"',
                'level: "day"',
                f'id: "{VALID_DIGEST_ID}"',
                "revision: 1",
                "date: 2026-03-14",
                'day_boundary: "00:00"',
                "inputs:",
                input_line,
                'written_at: "2026-04-02T08:00:00+08:00"',
                "---",
                "",
                "Legacy narrative first line.",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    payload = materialize.build_materialize_payload(date_from="2026-03", date_to="2026-03")

    assert payload["digest_count"] == 1
    assert payload["digest_skipped"] == []
    month_doc = _month_doc_text(data_dir, "2026", "03")
    assert "| 2026-03-14 | Legacy narrative first line. |" in month_doc
    # No descriptive fields: every digest facet table stays (none).
    digest_facets = month_doc.split("## Digest Facets")[1].split("## Facets")[0]
    assert digest_facets.count("| (none) | 0 | |") == 6


def test_stale_digest_stays_projected_without_a_stale_flag(tmp_path, monkeypatch) -> None:
    """A day that drifted after the digest keeps projecting until rewritten."""
    from tools.index_tree import materialize

    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    _write_digest(data_dir, day="2026-03-14", fragment_count=1)
    materialize.build_materialize_payload(date_from="2026-03", date_to="2026-03")

    # The day drifts: a second fragment is added after the digest was written.
    month_dir = data_dir / "Journals" / "2026" / "03"
    (month_dir / "life-index_2026-03-14_002.md").write_text(
        "---\ntitle: Raw 2\ndate: 2026-03-14\n---\n\nnewer words\n", encoding="utf-8"
    )

    payload = materialize.build_materialize_payload(
        date_from="2026-03", date_to="2026-03", incremental=True
    )
    assert payload["digest_count"] == 1
    month_doc = _month_doc_text(data_dir, "2026", "03")
    assert "| 2026-03-14 | Day story | Journals/2026/03/digest_2026-03-14.md | 1 |" in month_doc
    assert "stale" not in month_doc


# ---------------------------------------------------------------------------
# Fix 3: Markdown and manifest come from one in-memory read snapshot
# ---------------------------------------------------------------------------


def test_manifest_hashes_the_snapshot_the_markdown_was_rendered_from(tmp_path, monkeypatch) -> None:
    """A digest mutated between render and manifest build stamps no new hash."""
    from tools.index_tree import materialize

    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    _write_journal(data_dir)
    digest = _write_digest(data_dir, day="2026-03-14")

    original_write = materialize._write_text
    state = {"mutated": False}

    def write_then_mutate(path, text, *, dry_run):
        original_write(path, text, dry_run=dry_run)
        if not state["mutated"] and path.name == "index.md":
            # The first year/month doc is published: the specs (and therefore
            # both rendered Markdown and the manifest input) are already built.
            state["mutated"] = True
            digest.write_text(
                digest.read_text(encoding="utf-8").replace("Day story", "Changed later"),
                encoding="utf-8",
            )

    monkeypatch.setattr(materialize, "_write_text", write_then_mutate)

    payload = materialize.build_materialize_payload(date_from="2026-03", date_to="2026-03")

    assert state["mutated"] is True
    assert payload["digest_count"] == 1
    month_doc = _month_doc_text(data_dir, "2026", "03")
    assert "Day story" in month_doc
    assert "Changed later" not in month_doc

    # The manifest recorded the pre-mutation bytes, so the post-mutation file is
    # detected as a source change — the pre-mutation Markdown is never called
    # fresh on top of post-mutation bytes.
    stale = materialize.build_freshness_payload(date_from="2026-03", date_to="2026-03")
    assert stale["fresh"] is False
    assert stale["reasons"]["month:2026-03"] == "source_hash_mismatch"


def test_entry_source_hash_comes_from_the_read_that_rendered_it(tmp_path, monkeypatch) -> None:
    from tools.index_tree import materialize

    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    journal = _write_journal(data_dir)

    entries, _facts = materialize._collect_entries_with_scan("2026-03", "2026-03")

    assert len(entries) == 1
    assert entries[0].raw_sha256 == hashlib.sha256(journal.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# Fix 2: a fragment-named symlink to a digest is never a live fragment
# ---------------------------------------------------------------------------


def _symlink_or_skip(target: Path, link: Path) -> None:
    """Create a file symlink, or skip where the platform refuses one."""
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError):
        pytest.skip("file symlinks are not available on this platform")


def test_symlinked_digest_is_never_a_live_fragment(tmp_path, monkeypatch) -> None:
    """Zero leakage: neither scans nor direct reads treat a digest as an entry."""
    from tools.index_tree import materialize
    from tools.journal.__main__ import run_journal_get
    from tools.lib.journal_files import is_live_fragment_path, iter_journal_files
    from tools.steward.files import resolve_fragments

    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    digest = _write_digest(data_dir, day="2026-03-14")
    for fragment in digest.parent.glob("life-index_2026-03-14_*.md"):
        fragment.unlink()
    journals_dir = data_dir / "Journals"
    link = digest.parent / "life-index_2026-03-15_001.md"
    _symlink_or_skip(digest, link)

    # Fragments: the shared admission rule and the enumeration both refuse it.
    assert is_live_fragment_path(link, journals_dir) is False
    assert list(iter_journal_files(journals_dir)) == []

    # Steward C8 citation resolution never quotes digest text.
    resolution = resolve_fragments({VALID_DIGEST_ID})
    assert resolution.hits[VALID_DIGEST_ID] == []
    assert resolution.files_seen == 0

    # journal get refuses the path and the id-shaped scan hit.
    by_path = run_journal_get(path="Journals/2026/03/life-index_2026-03-15_001.md")
    assert by_path["success"] is False
    assert by_path["error"]["code"] == "JOURNAL_PATH_INVALID"
    by_id = run_journal_get(id=VALID_DIGEST_ID)
    assert by_id["success"] is False
    assert by_id["error"]["code"] == "JOURNAL_PATH_INVALID"

    # Index B never projects it as an entry (the digest stays a digest).
    entries, scan_facts = materialize._collect_entries_with_scan("2026-03", "2026-03")
    assert entries == []
    assert scan_facts["skipped"] == [
        {"path": "2026/03/life-index_2026-03-15_001.md", "reason": "resolves_to_non_fragment"}
    ]
    payload = materialize.build_materialize_payload(date_from="2026-03", date_to="2026-03")
    assert payload["entry_count"] == 0
    assert payload["digest_count"] == 1
    assert payload["digest_skipped"] == []


# ---------------------------------------------------------------------------
# Fix 5: digest-only scopes are navigable and removed scopes are cleaned up
# ---------------------------------------------------------------------------


def _digest_only_month(data_dir: Path) -> Path:
    """Drop the digest's fragments so its month holds only the digest."""
    digest = _write_digest(data_dir, day="2026-04-01")
    for fragment in digest.parent.glob("life-index_2026-04-01_*.md"):
        fragment.unlink()
    return digest


def test_digest_only_year_and_month_are_root_and_year_child_nodes(tmp_path, monkeypatch) -> None:
    from tools.index_tree import materialize

    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    _digest_only_month(data_dir)

    payload = materialize.build_materialize_payload(date_from="2026-04", date_to="2026-04")

    assert (payload["entry_count"], payload["digest_count"]) == (0, 1)
    root_doc = (data_dir / ".life-index" / "index-b" / "INDEX.md").read_text(encoding="utf-8")
    assert "| 2026 | 0 | 1 | .life-index/index-b/Journals/2026/index.md |" in root_doc
    year_doc = (data_dir / ".life-index" / "index-b" / "Journals" / "2026" / "index.md").read_text(
        encoding="utf-8"
    )
    assert "| 2026-04 | 0 | 1 | .life-index/index-b/Journals/2026/04/index.md |" in year_doc
    assert "| 2026-04-01 | Day story | Journals/2026/04/digest_2026-04-01.md | 1 |" in (
        _month_doc_text(data_dir, "2026", "04")
    )


def test_deleting_the_last_digest_removes_the_obsolete_scope_docs(tmp_path, monkeypatch) -> None:
    from tools.index_tree import materialize

    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    digest = _digest_only_month(data_dir)
    materialize.build_materialize_payload(date_from="2026-04", date_to="2026-04")
    month_doc = data_dir / ".life-index" / "index-b" / "Journals" / "2026" / "04" / "index.md"
    year_doc = data_dir / ".life-index" / "index-b" / "Journals" / "2026" / "index.md"
    assert month_doc.exists() and year_doc.exists()

    digest.unlink()

    stale = materialize.build_freshness_payload(date_from="2026-04", date_to="2026-04")
    assert stale["fresh"] is False
    assert stale["removed_scopes"] == ["month:2026-04", "year:2026"]
    assert stale["reasons"]["month:2026-04"] == "scope_removed"
    assert stale["reasons"]["year:2026"] == "scope_removed"

    ensured = materialize.build_ensure_payload(date_from="2026-04", date_to="2026-04")

    assert ensured["fallback"]["used"] is False
    assert ensured["freshness"]["fresh"] is True
    assert ensured["materialized"]["unlinked_docs"] == [
        ".life-index/index-b/Journals/2026/04/index.md",
        ".life-index/index-b/Journals/2026/index.md",
    ]
    assert not month_doc.exists()
    assert not year_doc.exists()
    root_doc = (data_dir / ".life-index" / "index-b" / "INDEX.md").read_text(encoding="utf-8")
    assert "Journals/2026/index.md" not in root_doc


def test_narrowed_scope_query_never_deletes_out_of_range_materialized_docs(
    tmp_path, monkeypatch
) -> None:
    from tools.index_tree import core, materialize

    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    _write_digest(data_dir, day="2026-03-10")
    _write_digest(data_dir, day="2026-04-10")

    materialize.build_materialize_payload()
    april_doc = data_dir / ".life-index" / "index-b" / "Journals" / "2026" / "04" / "index.md"
    assert april_doc.exists()

    # Narrowing discover to March must NEVER unlink April's valid materialized doc.
    discovered = core.build_discover_payload(date_from="2026-03", date_to="2026-03")
    assert discovered["data"]["digest_count"] == 1
    assert april_doc.exists()


def test_failed_unlink_keeps_removed_scope_tracked_for_retry(tmp_path, monkeypatch) -> None:
    from tools.index_tree import materialize

    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    digest = _digest_only_month(data_dir)
    materialize.build_materialize_payload(date_from="2026-04", date_to="2026-04")
    month_doc = data_dir / ".life-index" / "index-b" / "Journals" / "2026" / "04" / "index.md"
    assert month_doc.exists()

    digest.unlink()
    real_unlink = Path.unlink

    def _fail_month_unlink(self: Path, *args, **kwargs):
        if self == month_doc:
            raise PermissionError("locked")
        return real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", _fail_month_unlink)
    materialize.build_materialize_payload(date_from="2026-04", date_to="2026-04")
    assert month_doc.exists()

    # Next freshness check MUST still report stale because cleanup failed.
    freshness = materialize.build_freshness_payload(date_from="2026-04", date_to="2026-04")
    assert freshness["fresh"] is False
    assert "month:2026-04" in freshness["removed_scopes"]


def test_invalid_utf8_entries_keep_distinct_raw_byte_hashes(tmp_path, monkeypatch) -> None:
    from tools.index_tree import materialize

    data_dir = tmp_path / "Life-Index"
    monkeypatch.setenv("LIFE_INDEX_DATA_DIR", str(data_dir))
    month_dir = data_dir / "Journals" / "2026" / "05"
    month_dir.mkdir(parents=True, exist_ok=True)
    f1 = month_dir / "life-index_2026-05-01_001.md"
    f2 = month_dir / "life-index_2026-05-02_001.md"
    f1.write_bytes(b"\xff\xfeAAA")
    f2.write_bytes(b"\xff\xfeBBB")

    _, _, h1 = materialize._parse_frontmatter(f1)
    _, _, h2 = materialize._parse_frontmatter(f2)
    assert h1 != "missing" and h2 != "missing"
    assert h1 != h2
