from tests.unit.steward_test_support import (
    FRAGMENT_A_ID,
    fragment,
    first_write_payload,
    write_payload,
)
from tools.user_profile.show import show_user_profile
from tools.user_profile.write import write_user_profile


def test_user_profile_date_preconditions_and_refresh(isolated_data_dir):
    body = "## identity\n- 12345678 reader ⤷ - ⤷ inferred\n## preferences\n## wellbeing\n## focus"
    refused = write_user_profile(first_write_payload(body.replace(" ⤷ - ", " ⤷ 2020-01-02 ")))
    assert refused["error"]["code"] == "E1002"
    assert refused["error"]["details"]["reason"] == "date_must_be_pending"
    first = write_user_profile(first_write_payload(body))
    today = first["written_at"][:10]
    path = isolated_data_dir / "user_profile.md"
    path.write_bytes(
        path.read_bytes().replace(today.encode() + " ⤷".encode(), "2020-02-29 ⤷".encode())
    )
    full = show_user_profile()
    assert full["items"][0]["date"] == "2020-02-29"
    for changed in (
        full["text"].replace("reader", "writer"),
        full["text"].replace("2020-02-29", today),
        full["text"]
        .replace("## identity", "## identity\n## preferences")
        .replace("\n## preferences\n## wellbeing", "\n## wellbeing"),
        full["text"].replace("inferred", "hand"),
    ):
        refused = write_user_profile(write_payload(changed, full["file_sha256"]))
        assert refused["error"]["details"]["reason"] == "date_must_be_pending"
    replay = write_user_profile(write_payload(full["text"], full["file_sha256"]))
    assert replay["deduplicated"]
    refreshed = write_user_profile(write_payload(body, full["file_sha256"]))
    assert refreshed["changed"] == ["12345678"]
    assert show_user_profile()["items"][0]["date"] == refreshed["written_at"][:10]


def test_user_profile_quote_pointer_and_hand_adoption(isolated_data_dir):
    fragment(isolated_data_dir, text="exact quote")
    body = (
        "## identity\n## preferences\n## wellbeing\n## focus\n"
        f"- 12345678 running ⤷ - ⤷ {FRAGMENT_A_ID} ⤷ - ⤷ exact quote\n"
        "- 11111111 [exercise] ⤷ - ⤷ →12345678"
    )
    error = write_user_profile(first_write_payload(body.replace("exact quote", "absent")))
    assert error["error"]["details"]["reason"] == "quote_not_found"
    assert write_user_profile(first_write_payload(body))["success"]
    path = isolated_data_dir / "user_profile.md"
    path.write_bytes(path.read_bytes() + b"- handwritten\n")
    full = show_user_profile()
    assert full["items"][0]["source_state"] == "unchanged"
    assert full["items"][1]["target_present"]
    adopted = full["text"].replace("- handwritten", "- 22222222 handwritten ⤷ - ⤷ hand")
    result = write_user_profile(write_payload(adopted, full["file_sha256"]))
    assert result["success"]
    assert show_user_profile()["items"][2]["date"] == result["written_at"][:10]
