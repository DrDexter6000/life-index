import hashlib

import pytest

from tests.unit.steward_test_support import first_write_payload
from tools.user_profile.show import show_user_profile
from tools.user_profile.write import write_user_profile


def test_user_profile_full_view_live_graph_hint(isolated_data_dir):
    graph = isolated_data_dir / "entity_graph.yaml"
    for content in (None, "", "entities: [", "people: [legacy]"):
        if content is not None:
            graph.write_text(content, encoding="utf-8")
        shown = show_user_profile("full")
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
    shown = show_user_profile("full")
    assert shown["self_entity_id"] == "person_me"
    assert "entity profile --id person_me --json" in shown["entity_graph_hint"]


def test_user_profile_session_is_strictly_single_file_and_sanitizes_problems(
    isolated_data_dir, monkeypatch
):
    from tools.steward import show
    from tools.user_profile import show as profile_show

    def forbidden(*args, **kwargs):
        pytest.fail("session must read only user_profile.md")

    monkeypatch.setattr(show, "read_steward_revisions", forbidden)
    monkeypatch.setattr(show, "resolve_fragments", forbidden)
    monkeypatch.setattr(profile_show, "load_entity_graph", forbidden)
    lines = [f"- {i:08x} fact ⤷ - ⤷ inferred" for i in range(80)]
    body = "\n".join(["## identity", *lines, "## preferences", "## wellbeing", "## focus"])
    assert write_user_profile(first_write_payload(body))["success"]
    shown = show_user_profile("session")
    assert not shown["long"]
    assert "self_entity_id" not in shown
    assert "entity profile" in shown["entity_graph_hint"]
    assert set(shown["items"][0]) == {"id", "section", "text", "date", "source_kind"}
    path = isolated_data_dir / "user_profile.md"
    assert shown["file_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert not {"text", "revisions", "persona"} & shown.keys()
    path.write_bytes(path.read_bytes() + b"- handwritten\n")
    assert show_user_profile("session")["long"]

    # Broken source line must report line+kind in session view without leaking raw quote/SHA.
    broken = (
        path.read_text(encoding="utf-8")
        + "- abcdef12 x ⤷ 2026-12-14 ⤷ "
        + "0" * 32
        + " ⤷ "
        + "1" * 64
        + " ⤷ secret-raw-quote-without-valid-form\n"
    )
    # Corrupt separator so parser flags a grammar problem containing raw source text.
    broken = broken.replace(" ⤷ " + "1" * 64, " ⤷ badsha")
    path.write_text(broken, encoding="utf-8")
    broken_session = show_user_profile("session")
    assert broken_session["problems"]
    for prob in broken_session["problems"]:
        assert set(prob) == {"line", "kind"}
        assert "secret-raw-quote" not in str(prob)
