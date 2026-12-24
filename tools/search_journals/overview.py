"""What a search found as a whole, stated before any single result.

One page shows a few entries while an archive of a lifetime can hold thousands
that match. The overview opens every search response, so a caller that reads only
the beginning still learns how many entries match, where they lie and how to get
the rest: a page size may limit what is displayed, never hide that there is more
(CHARTER §1.11).
"""

import hashlib
from collections import Counter
from typing import Any, Sequence

_LEVELS = ("literal", "all_terms", "partial")


def _hint(
    coverage: dict[str, Any], offset: int, outside_filters: int, uncounted: bool = False
) -> str:
    total, returned = coverage["observed_total"], coverage["returned"]
    if not total:
        said = "No entry matches."
    elif coverage["next_offset"] is not None:
        said = (
            f"This page holds entries {offset + 1}-{offset + returned} of {total}. "
            f"More exist: repeat the same search with offset {coverage['next_offset']}."
        )
    elif returned == total:
        said = f"All {total} matching entries are on this page."
    elif returned:
        said = f"Last page: entries {offset + 1}-{offset + returned} of {total}."
    else:
        said = f"Offset {offset} is past the last of {total} entries."
    if outside_filters:
        said += f" {outside_filters} more match the words but lie outside the given filters."
    elif uncounted:
        said += " Entries outside the given filters were not counted."
    missing = [reason for reason in coverage["partial_reasons"] if reason != "unread_page"]
    if missing:
        said += f" Entries may be missing from the total ({', '.join(missing)})."
    return said


def build_overview(
    matches: Sequence[dict[str, Any]],
    coverage: dict[str, Any],
    *,
    offset: int = 0,
    performance: dict[str, Any] | None = None,
    wordings: Sequence[str] = (),
) -> dict[str, Any]:
    """Describe the whole ranked list ``matches``, of which ``coverage`` is one page.

    ``result_set`` names this exact list. When it differs between two pages,
    entries were added or moved in between and paging should start over.
    """
    performance = performance or {}
    outside_filters = int(performance.get("matches_outside_filters") or 0)
    paths = "\n".join(str(item.get("path") or item.get("rel_path") or "") for item in matches)
    overview: dict[str, Any] = {
        "total_matches": coverage["observed_total"],
        "returned": coverage["returned"],
        "offset": offset,
        "next_offset": coverage["next_offset"],
        "hint": _hint(coverage, offset, outside_filters, "outside_filters_unknown" in performance),
        "result_set": hashlib.sha256(paths.encode("utf-8")).hexdigest()[:12],
    }
    if "matches_outside_filters" in performance:
        overview["outside_filters"] = outside_filters
    levels = Counter(item.get("match_level") or "other" for item in matches)
    if any(level in levels for level in _LEVELS):
        overview["by_match_level"] = {
            level: levels[level] for level in (*_LEVELS, "other") if levels[level]
        }
    judged = [item for item in matches if "matched_wordings" in item]
    # Without a verdict on the entries, a zero would be a false statement.
    if wordings and (judged or not matches):
        answered = Counter(text for item in judged for text in item["matched_wordings"])
        overview["by_wording"] = {text: answered[text] for text in wordings}
    years = Counter(str(item.get("date") or "")[:4] or "unknown" for item in matches)
    overview["by_year"] = dict(sorted(years.items(), reverse=True))
    return overview


def searched_wordings(result: dict[str, Any]) -> list[str]:
    """The question and its other wordings as searched, when there were any others."""
    from ..lib.chinese_tokenizer import normalize_query

    asked = result.get("query_params") or {}
    if not asked.get("also"):
        return []
    return list(dict.fromkeys(map(normalize_query, [asked["query"], *asked["also"]])))
