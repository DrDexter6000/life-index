import pytest

from tools.lib.c8_documents import USER_PROFILE
from tools.steward.files import parse_body


@pytest.mark.parametrize("date", ["2026-02-30", "bad-date", "20260101", "-", "2026-1-01"])
def test_user_profile_invalid_stored_date(date):
    body = (
        f"## identity\n- 12345678 example ⤷ {date} ⤷ inferred\n"
        "## preferences\n## wellbeing\n## focus"
    )
    parsed = parse_body(body, first_line=1, spec=USER_PROFILE)
    assert [(p["line"], p["kind"]) for p in parsed.problems] == [(2, "bad_date")]
