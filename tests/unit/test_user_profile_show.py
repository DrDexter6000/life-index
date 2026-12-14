import pytest

from tests.unit.steward_test_support import first_write_payload
from tools.user_profile.show import show_user_profile
from tools.user_profile.write import write_user_profile


@pytest.mark.parametrize("view", ["full", "session"])
def test_user_profile_live_graph_hint(isolated_data_dir, view):
    graph = isolated_data_dir / "entity_graph.yaml"
    for content in (None, "", "entities: [", "people: [legacy]"):
        if content is not None:
            graph.write_text(content, encoding="utf-8")
        shown = show_user_profile(view)
        assert shown["success"] and shown["self_entity_id"] is None
        assert "life-index entity --list" in shown["entity_graph_hint"]
    graph.write_text(
        (
            "entities:\n"
            "- id: person_me\n"
            "  primary_name: Me\n"
            "  type: actor\n"
            "  aliases: []\n"
            "  attributes: {kind: human, self: true}\n"
            "  relationships: []\n"
        ),
        encoding="utf-8",
    )
    shown = show_user_profile(view)
    assert shown["self_entity_id"] == "person_me"
    assert "entity profile --id person_me --json" in shown["entity_graph_hint"]


def test_user_profile_session_and_cap(isolated_data_dir, monkeypatch):
    from tools.steward import show

    def forbidden(*args):
        pytest.fail("session traversed revisions or fragments")

    monkeypatch.setattr(show, "read_steward_revisions", forbidden)
    monkeypatch.setattr(show, "resolve_fragments", forbidden)
    lines = [f"- {i:08x} fact ⤷ - ⤷ inferred" for i in range(80)]
    body = "\n".join(["## identity", *lines, "## preferences", "## wellbeing", "## focus"])
    assert write_user_profile(first_write_payload(body))["success"]
    shown = show_user_profile("session")
    assert not shown["long"]
    assert set(shown["items"][0]) == {"id", "section", "text", "date", "source_kind"}
    assert not {"file_sha256", "text", "revisions", "persona"} & shown.keys()
    path = isolated_data_dir / "user_profile.md"
    path.write_bytes(path.read_bytes() + b"- handwritten\n")
    assert show_user_profile("session")["long"]
