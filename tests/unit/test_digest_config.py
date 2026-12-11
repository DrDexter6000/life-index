"""The ``digest.day_boundary`` setting: one accessor, read per call.

Row 60 of the digest test matrix. The key is documented in ``docs/API.md``; the
attribution rule it feeds is in ``docs/ARCHITECTURE.md``.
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


def test_default_when_the_key_is_absent(isolated_data_dir: Path):
    """No config file at all means the documented default."""
    assert get_day_boundary() == DEFAULT_DAY_BOUNDARY == "04:00"
    assert not get_config_file().exists()


def test_day_boundary_setting_is_read_per_call(isolated_data_dir: Path):
    """Changing config.yaml between two calls in one process is seen."""
    config_file = get_config_file()
    _write_config(config_file, 'digest:\n  day_boundary: "04:00"\n')
    assert get_day_boundary() == "04:00"

    _write_config(config_file, 'digest:\n  day_boundary: "05:30"\n')
    assert get_day_boundary() == "05:30"

    _write_config(config_file, "search:\n  default_level: 3\n")
    assert get_day_boundary() == "04:00"


def test_h_mm_is_canonicalised(isolated_data_dir: Path):
    """``4:00`` means ``04:00``; the canonical form is what a digest records."""
    _write_config(get_config_file(), 'digest:\n  day_boundary: "4:00"\n')
    assert get_day_boundary() == "04:00"
    assert canonical_day_boundary("7:05") == "07:05"
    with pytest.raises(DayBoundaryConfigError):
        canonical_day_boundary("7:5")


@pytest.mark.parametrize(
    "yaml_value, expected",
    [
        ('"25:00"', "25:00"),
        ('"04:60"', "04:60"),
        ('"04:00:00"', "04:00:00"),
        ('"24:00"', "24:00"),
        ('"0400"', "0400"),
        ('""', ""),
        # Unquoted, YAML reads "4:00" as the sexagesimal integer 240 minutes.
        ("4:00", 240),
        ("240", 240),
    ],
)
def test_malformed_values_raise(isolated_data_dir: Path, yaml_value, expected):
    """Anything outside ``00:00``-``23:59`` in HH:MM form is refused."""
    _write_config(get_config_file(), f"digest:\n  day_boundary: {yaml_value}\n")
    with pytest.raises(DayBoundaryConfigError) as excinfo:
        get_day_boundary()
    assert excinfo.value.value == expected
    assert excinfo.value.config_file == str(get_config_file())


def test_prepare_reports_a_config_error_as_e0003(isolated_data_dir: Path):
    """A malformed setting refuses ``digest prepare`` with the documented code."""
    from tools.digest.prepare import prepare_day

    _write_config(get_config_file(), 'digest:\n  day_boundary: "2am"\n')
    result = prepare_day("2026-03-07")
    assert result["success"] is False
    assert result["error"]["code"] == "E0003"
    details = result["error"]["details"]
    assert details["key"] == "digest.day_boundary"
    assert details["value"] == "2am"
    assert details["expected"] == "HH:MM (00:00-23:59)"
    assert details["path"] == str(get_config_file())


def test_the_setting_moves_the_day_boundary(isolated_data_dir: Path):
    """The configured boundary decides which day a fragment lands on."""
    from tests.unit.digest_test_support import FRAGMENT_A_ID, fragment_content, write_fragment
    from tools.digest.prepare import prepare_day

    write_fragment(
        isolated_data_dir,
        wall_day="2026-03-07",
        seq=1,
        content=fragment_content(
            fragment_id=FRAGMENT_A_ID, wall="2026-03-07T05:30:00", text="early morning"
        ),
    )
    assert prepare_day("2026-03-07")["inputs_total"] == 1
    assert prepare_day("2026-03-06")["inputs_total"] == 0

    _write_config(get_config_file(), 'digest:\n  day_boundary: "06:00"\n')
    assert prepare_day("2026-03-07")["inputs_total"] == 0
    assert prepare_day("2026-03-06")["inputs_total"] == 1
