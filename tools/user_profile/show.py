"""Read the standing profile and point to the live entity graph."""

from typing import Any

from ..lib.c8_documents import USER_PROFILE
from ..lib.entity_graph import load_entity_graph
from ..lib.paths import get_user_data_dir
from ..steward.show import show_steward


def _self_entity_id() -> str | None:
    try:
        entities = load_entity_graph(get_user_data_dir() / "entity_graph.yaml")
        for entity in entities:
            attributes = entity.get("attributes")
            if isinstance(attributes, dict) and attributes.get("self") is True:
                anchor = entity.get("id")
                return anchor if isinstance(anchor, str) and anchor else None
    except Exception:
        # The auxiliary graph can be absent, unreadable, or in a legacy format.
        return None
    return None


SESSION_ENTITY_GRAPH_HINT = (
    "如需了解用户的人物/项目实体关系，可先运行 life-index health --json 取得 self_entity_id，"
    "再运行 life-index entity profile --id <self_entity_id> --json（或查看 entity_graph.yaml）。"
)


def show_user_profile(view: str = "full") -> dict[str, Any]:
    result = show_steward(view, USER_PROFILE)
    result["schema_version"] = USER_PROFILE.schema_version
    if result["success"]:
        if view == "session":
            # O(1) single-file contract: never open entity_graph.yaml in session view.
            result["entity_graph_hint"] = SESSION_ENTITY_GRAPH_HINT
        else:
            anchor = _self_entity_id()
            result["self_entity_id"] = anchor
            result["entity_graph_hint"] = (
                (
                    f"如需了解用户的人物/项目实体关系，可运行 life-index entity profile "
                    f"--id {anchor} --json（或查看 entity_graph.yaml）。"
                )
                if anchor
                else "如需了解实体与人物关系，可查看 entity_graph.yaml（或运行 life-index entity --list）。"
            )
    return result
