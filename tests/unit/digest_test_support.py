"""Shared builders for the digest command tests (no test cases live here).

Writing a fragment file by hand (rather than through ``fragment add``) keeps the
exact bytes, and therefore the fingerprint the digest stores, known to the test.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

FRAGMENT_A_ID = "5bad8594aa11bb22cc33dd44ee55ff66"
FRAGMENT_B_ID = "0123456789abcdef0123456789abcdef"
FRAGMENT_C_ID = "fedcba9876543210fedcba9876543210"

DEFAULT_WRITTEN_BY = {
    "persona": "host-agent",
    "harness": "example-harness",
    "model": "example-model",
}


def fragment_content(*, fragment_id: str, wall: str, text: str, offset: str = "+08:00") -> str:
    """The canonical fragment file text for a wall clock ``YYYY-MM-DDTHH:MM:SS``."""
    return (
        "---\n"
        "schema_version: 3\n"
        'kind: "fragment"\n'
        f'id: "{fragment_id}"\n'
        f"date: {wall}\n"
        f'expressed_at: "{wall}{offset}"\n'
        f'ingested_at: "{wall}{offset}"\n'
        "---\n"
        "\n"
        f"{text}\n"
    )


def write_fragment(
    data_dir: Path,
    *,
    wall_day: str,
    seq: int,
    content: str,
    folder_month: str | None = None,
) -> Path:
    """Write one fragment at ``Journals/<folder_month>/life-index_<wall_day>_<seq>.md``."""
    month = folder_month or wall_day[:7].replace("-", "/")
    path = data_dir / "Journals" / month / f"life-index_{wall_day}_{seq:03d}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="")
    return path


def rel_path(data_dir: Path, path: Path) -> str:
    return path.relative_to(data_dir).as_posix()


def snapshot_payload(prepare_envelope: dict[str, Any]) -> dict[str, Any]:
    """The ``snapshot`` object a write must echo back from a prepare envelope.

    Since A2 that is literally the prepare envelope's own ``snapshot``: the
    playbook tells a host agent to send it back unchanged.
    """
    return dict(prepare_envelope["snapshot"])


def write_payload(
    prepare_envelope: dict[str, Any],
    body: str,
    *,
    written_by: Any = DEFAULT_WRITTEN_BY,
    snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """One ready-to-send ``digest write`` payload from a prepare envelope."""
    payload: dict[str, Any] = {
        "date": prepare_envelope["date"],
        "body": body,
        "snapshot": snapshot_payload(prepare_envelope) if snapshot is None else snapshot,
    }
    if written_by is not None:
        payload["written_by"] = written_by
    return payload


def marker(fragment_id: str) -> str:
    """The 8-character source marker the grammar accepts."""
    return f"〔{fragment_id[:8]}〕"
