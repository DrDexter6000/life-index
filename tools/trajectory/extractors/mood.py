"""Mood extractor: explicit frontmatter ``mood`` entries only.

Moods are user-stated facts, not inferences. Only ``metadata["mood"]`` is
trusted; body text and emojis are never mined for mood labels, and values
are kept verbatim in their original language (e.g. ``"踏实"`` or
``"stressed"``).
"""

from __future__ import annotations

from typing import Any, Dict, List


def extract_mood(metadata: Dict[str, Any], body: str) -> List[str]:
    """Return explicit frontmatter mood strings, deduplicated in original order.

    ``body`` is accepted so the shared extractor signature
    ``(metadata, body)`` stays uniform; it is intentionally ignored.
    """
    del body

    raw = metadata.get("mood")
    if isinstance(raw, str):
        candidates: List[Any] = [raw]
    elif isinstance(raw, list):
        candidates = list(raw)
    else:
        return []

    values: List[str] = []
    seen: set[str] = set()
    for item in candidates:
        if not isinstance(item, str):
            continue
        value = item.strip()
        if value and value not in seen:
            seen.add(value)
            values.append(value)
    return values
