"""
Life Index - Topic Taxonomy (Deterministic)
===========================================
Valid topic set for journal classification.

This is the deterministic SSOT for topic validation. It does not
depend on any LLM, network, or optional dependency.
"""

from typing import Any

from .text_normalize import normalize_text_list

VALID_TOPICS: set[str] = {
    "work",
    "learn",
    "health",
    "relation",
    "think",
    "create",
    "life",
}


def topic_warnings(topic: Any, journal_path: str | None) -> dict[str, Any]:
    """Return ``{"warnings": [...]}`` for out-of-vocabulary topics, else ``{}``.

    The caller merges it into a result whose entry is saved either way.
    ``journal_path`` is the saved file the correction command targets, or
    ``None`` for a preview that saved nothing. Which topic fits is the
    caller's judgment, so the command carries a placeholder, not a guess.
    """
    invalid = [value for value in normalize_text_list(topic) if value not in VALID_TOPICS]
    if not invalid:
        return {}
    valid = sorted(VALID_TOPICS)
    warning = {
        "code": "topic_not_in_vocabulary",
        "field": "topic",
        "invalid_values": invalid,
        "valid_values": valid,
        "message": (
            f"topic values outside the vocabulary: {', '.join(invalid)}; "
            f"valid topics: {', '.join(valid)}. "
            "--set-topic replaces the whole list, so repeat the values to keep."
        ),
        "suggested_command": (
            f'life-index edit --journal "{journal_path}" --set-topic "<topic>[,<topic>]"'
            if journal_path
            else None
        ),
    }
    return {"warnings": [warning]}


__all__ = ["VALID_TOPICS", "topic_warnings"]
