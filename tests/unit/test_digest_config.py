"""The retired ``digest.day_boundary`` setting and the surviving boundary rules.

The configurable boundary was retired (M1A): the digest day boundary is the
natural calendar day ``00:00``, ``get_day_boundary()`` never reads config and
never raises, and a leftover -- even invalid -- ``digest.day_boundary`` key is
ignored. What still validates boundaries is ``canonical_day_boundary``: the
stored ``day_boundary`` of an existing digest and the ``snapshot.day_boundary``
a ``digest write`` payload echoes back. The key's contract is documented in
``docs/API.md``; the attribution rule it feeds is in ``docs/ARCHITECTURE.md``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tools.lib.config import (
    DEFAULT_DAY_BOUNDARY,
    DayBoundaryConfigError,
    canonical_day_boundary,
    get_day_boundary,
)
from tools.lib.paths import get_config_file


def _write_config(config_file: Path, text: str) -> None:
    config_file.parent.mkdir(parents=True, exist_ok=True)
    config_file.write_text(text, encoding="utf-8")


def test_default_is_the_natural_day(isolated_data_dir: Path):
    """No config file at all means the natural calendar day."""
    assert get_day_boundary() == DEFAULT_DAY_BOUNDARY == "00:00"
    assert not get_config_file().exists()


def test_a_leftover_setting_is_ignored(isolated_data_dir: Path):
    """A valid leftover ``digest.day_boundary`` no longer moves the boundary."""
    config_file = get_config_file()
    _write_config(config_file, 'digest:\n  day_boundary: "04:00"\n')
    assert get_day_boundary() == "00:00"

    _write_config(config_file, 'digest:\n  day_boundary: "05:30"\n')
    assert get_day_boundary() == "00:00"

    _write_config(config_file, "search:\n  default_level: 3\n")
    assert get_day_boundary() == "00:00"


@pytest.mark.parametrize(
    "yaml_value",
    ['"25:00"', '"04:60"', '"04:00:00"', '"24:00"', '"0400"', '""', "4:00", "240", '"2am"'],
)
def test_a_malformed_leftover_setting_is_ignored(isolated_data_dir: Path, yaml_value: str):
    """An invalid leftover value is ignored, never an ``E0003`` refusal."""
    _write_config(get_config_file(), f"digest:\n  day_boundary: {yaml_value}\n")
    assert get_day_boundary() == "00:00"


def test_a_non_mapping_digest_section_is_ignored(isolated_data_dir: Path):
    """A ``digest`` section that is not a mapping cannot break the accessors."""
    _write_config(get_config_file(), "digest: [not, a, mapping]\n")
    assert get_day_boundary() == "00:00"


def test_h_mm_is_still_canonicalised_for_stored_values(isolated_data_dir: Path):
    """``canonical_day_boundary`` keeps validating stored/echoed values."""
    assert canonical_day_boundary("4:00") == "04:00"
    assert canonical_day_boundary("00:00") == "00:00"
    assert canonical_day_boundary("7:05") == "07:05"
    with pytest.raises(DayBoundaryConfigError):
        canonical_day_boundary("7:5")
    with pytest.raises(DayBoundaryConfigError):
        canonical_day_boundary("25:00")


def test_prepare_ignores_a_malformed_leftover_setting(isolated_data_dir: Path):
    """A malformed setting no longer refuses ``digest prepare`` with ``E0003``."""
    from tools.digest.prepare import prepare_day

    _write_config(get_config_file(), 'digest:\n  day_boundary: "2am"\n')
    result = prepare_day("2026-03-07")
    assert result["success"] is True, result
    assert result["day_boundary"] == "00:00"
    assert result["error"] is None


def test_new_fragments_attribute_under_the_natural_day(isolated_data_dir: Path):
    """The boundary is ``00:00``: a wall-clock morning stays on its own day."""
    from tests.unit.digest_test_support import FRAGMENT_A_ID, fragment_content, write_fragment
    from tools.digest.prepare import prepare_day

    write_fragment(
        isolated_data_dir,
        wall_day="2026-03-07",
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID, wall="2026-03-07T02:30:00", text="early morning"
        ),
    )
    assert prepare_day("2026-03-07")["inputs_total"] == 1
    assert prepare_day("2026-03-06")["inputs_total"] == 0

    # Even a leftover legacy setting cannot move it to the previous day.
    _write_config(get_config_file(), 'digest:\n  day_boundary: "04:00"\n')
    assert prepare_day("2026-03-07")["inputs_total"] == 1
    assert prepare_day("2026-03-06")["inputs_total"] == 0
