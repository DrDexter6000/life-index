"""Entity graph quality audit — CLI detection, Agent decision."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from tools.entity.duplicates import (
    confirmed_entities as _confirmed_entities,
    count_confirmed_duplicate_names as count_confirmed_duplicate_names,
    entity_names as _entity_names,
    normalize_entity_name as normalize_entity_name,
    reviewed_distinct_pairs as _reviewed_distinct_pairs,
)
from tools.lib.entity_graph import load_entity_graph
from tools.lib.entity_schema import get_boost_decay_defaults
from tools.lib.journal_files import iter_journal_files

SELF_ANCHOR_COMMAND = "life-index entity --set-self --id ENTITY_ID --json"

# Kinship term mapping for semantic duplicate detection
_KINSHIP_MAP: dict[str, set[str]] = {
    "妈妈": {"母亲", "妈", "老妈", "mom", "mother"},
    "母亲": {"妈妈", "妈", "老妈", "mom", "mother"},
    "爸爸": {"父亲", "爸", "老爸", "dad", "father"},
    "父亲": {"爸爸", "爸", "老爸", "dad", "father"},
    "奶奶": {"祖母", "奶奶"},
    "爷爷": {"祖父", "爷爷"},
    "外公": {"外祖父"},
    "外婆": {"外祖母"},
}


def audit_entity_graph(
    graph_path: Path,
    journals_dir: Path | None = None,
) -> dict[str, Any]:
    """Run entity graph quality audit, return structured report.

    Detection types:
    1. possible_duplicate — primary_name/alias overlap or high similarity
    2. candidate_entity/candidate_relationship — pending human judgment
    3. incomplete_relationship — frequent co-occurrence without relationship record

    Returns:
        {
            "audit_date": str,
            "total_entities": int,
            "issues": [{"type", "severity", ...}],
            "summary": {"high": int, "medium": int, "low": int},
        }
    """
    # yaml resolves at call time: this module may be first-imported while a
    # test harness has a stub in sys.modules["yaml"], and a module-level
    # binding would cache the stub for every later caller.
    import yaml

    if not graph_path.exists():
        report = _empty_report()
        report["boost_decay"] = _load_boost_decay(None)
        return report

    from tools.lib.entity_schema import EntityGraphValidationError

    try:
        with graph_path.open("r", encoding="utf-8") as f:
            raw_data = yaml.safe_load(f)
        data = {"entities": []} if raw_data is None else raw_data
        if not isinstance(data, dict):
            raise EntityGraphValidationError(
                f"entity graph root must be a mapping, got {type(data).__name__}"
            )
        entities = load_entity_graph(graph_path)
    except (EntityGraphValidationError, yaml.YAMLError, OSError, UnicodeError) as exc:
        code = exc.code if isinstance(exc, EntityGraphValidationError) else "ENTITY_SCHEMA_INVALID"
        report = _empty_report()
        report["issues"] = [
            {
                "type": "schema_issue",
                "severity": "high",
                "code": code,
                "description": str(exc),
                "details": exc.details if isinstance(exc, EntityGraphValidationError) else {},
            }
        ]
        report["summary"] = {"high": 1, "medium": 0, "low": 0}
        report["boost_decay"] = _load_boost_decay(None)
        return report
    issues: list[dict[str, Any]] = []
    facts: dict[str, Any] = {"zero_journal_reference_entities": []}
    info: list[dict[str, str]] = []
    fact_annotations: dict[str, Any] = {
        "zero_journal_reference_entities": {
            "classification": "neutral_fact",
            "is_issue": False,
            "message": (
                "Zero journal references are neutral facts for observability, "
                "not an issue and not an action recommendation."
            ),
        }
    }

    # 1. Duplicate detection
    issues.extend(_detect_duplicates(entities))

    # 2. Zero-reference facts (requires journals_dir). User-confirmed graph
    # entries are authoritative; a missing journal reference is not an issue.
    if journals_dir is not None:
        facts["zero_journal_reference_entities"] = _detect_zero_reference_entities(
            entities, journals_dir
        )

    # 3. Pending candidate review
    issues.extend(_detect_candidate_items(entities))

    # 4. Neutral self-anchor hint
    info.extend(_detect_self_anchor_info(entities))

    # 5. Incomplete relationships (requires journals_dir)
    if journals_dir is not None:
        issues.extend(_detect_incomplete_relationships(entities, journals_dir))

    # Build summary
    summary = {"high": 0, "medium": 0, "low": 0}
    for issue in issues:
        sev = issue["severity"]
        if sev in summary:
            summary[sev] += 1

    return {
        "audit_date": date.today().isoformat(),
        "total_entities": len(entities),
        "issues": issues,
        "summary": summary,
        "facts": facts,
        "fact_annotations": fact_annotations,
        "info": info,
        "boost_decay": _load_boost_decay(data),
    }


def _entity_ref(entity: dict[str, Any]) -> dict[str, str]:
    return {"entity_id": entity["id"], "primary_name": entity.get("primary_name", "")}


def _entity_refs_by_ids(
    entities: list[dict[str, Any]], ids: list[str | None]
) -> list[dict[str, str]]:
    by_id = {entity["id"]: entity for entity in entities}
    refs: list[dict[str, str]] = []
    for entity_id in ids:
        if not entity_id:
            continue
        entity = by_id.get(entity_id)
        refs.append(
            {
                "entity_id": str(entity_id),
                "primary_name": entity.get("primary_name", "") if entity else "",
            }
        )
    return refs


def _detect_self_anchor_info(entities: list[dict[str, Any]]) -> list[dict[str, str]]:
    has_confirmed_human_actor = any(
        entity.get("type") == "actor"
        and entity.get("status", "confirmed") == "confirmed"
        and (entity.get("attributes") or {}).get("kind", "human") == "human"
        for entity in entities
    )
    has_self = any((entity.get("attributes") or {}).get("self") is True for entity in entities)
    if not has_confirmed_human_actor or has_self:
        return []
    return [
        {
            "type": "self_anchor_missing",
            "severity": "info",
            "message": "Entity graph has confirmed actor entities but no self anchor.",
            "suggested_command": SELF_ANCHOR_COMMAND,
        }
    ]


def _detect_duplicates(entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Detect possible duplicate entities."""
    issues: list[dict[str, Any]] = []
    confirmed_entities = _confirmed_entities(entities)
    reviewed_distinct_pairs = _reviewed_distinct_pairs(confirmed_entities)

    # Check alias/primary_name overlap between different entities
    seen_pairs: set[frozenset[str]] = set()
    for entity_a in confirmed_entities:
        for entity_b in confirmed_entities:
            if entity_a["id"] >= entity_b["id"]:
                continue
            pair = frozenset([entity_a["id"], entity_b["id"]])
            if pair in seen_pairs:
                continue
            if pair in reviewed_distinct_pairs:
                seen_pairs.add(pair)
                continue

            # Alias overlap (case/whitespace-insensitive)
            overlap = _entity_names(entity_a) & _entity_names(entity_b)
            if overlap:
                seen_pairs.add(pair)
                issues.append(
                    {
                        "type": "possible_duplicate",
                        "severity": "high",
                        "entities": [
                            entity_a.get("primary_name", ""),
                            entity_b.get("primary_name", ""),
                        ],
                        "entity_ids": [entity_a["id"], entity_b["id"]],
                        "entity_refs": [_entity_ref(entity_a), _entity_ref(entity_b)],
                        "confidence": 1.0,
                        "evidence": f"alias overlap: {overlap}",
                        "suggested_action": "merge",
                    }
                )
                continue

            # Kinship similarity
            name_a = entity_a.get("primary_name", "")
            name_b = entity_b.get("primary_name", "")
            if name_a in _KINSHIP_MAP and name_b in _KINSHIP_MAP.get(name_a, set()):
                seen_pairs.add(pair)
                issues.append(
                    {
                        "type": "possible_duplicate",
                        "severity": "high",
                        "entities": [name_a, name_b],
                        "entity_ids": [entity_a["id"], entity_b["id"]],
                        "entity_refs": [_entity_ref(entity_a), _entity_ref(entity_b)],
                        "confidence": 0.9,
                        "evidence": f"kinship synonyms: {name_a} ↔ {name_b}",
                        "suggested_action": "merge",
                    }
                )
                continue

            # Edit distance (Levenshtein ≤ 1, length > 2)
            if len(name_a) > 2 and len(name_b) > 2 and _levenshtein(name_a, name_b) <= 1:
                seen_pairs.add(pair)
                issues.append(
                    {
                        "type": "possible_duplicate",
                        "severity": "medium",
                        "entities": [name_a, name_b],
                        "entity_ids": [entity_a["id"], entity_b["id"]],
                        "entity_refs": [_entity_ref(entity_a), _entity_ref(entity_b)],
                        "confidence": 0.7,
                        "evidence": "similar names: edit distance ≤ 1",
                        "suggested_action": "merge",
                    }
                )

    return issues


def _detect_zero_reference_entities(
    entities: list[dict[str, Any]],
    journals_dir: Path,
) -> list[dict[str, str]]:
    """Return confirmed/candidate entity refs with zero journal references.

    This is a neutral fact for observability only, not an audit issue.
    """
    import yaml

    # Collect all referenced names from journal frontmatter
    referenced_names: set[str] = set()

    if journals_dir.exists():
        for md_file in iter_journal_files(journals_dir):
            try:
                content = md_file.read_text(encoding="utf-8")
                if not content.startswith("---"):
                    continue
                end = content.find("---", 3)
                if end < 0:
                    continue
                fm_text = content[3:end]
                try:
                    fm = yaml.safe_load(fm_text) or {}
                except yaml.YAMLError:
                    continue
                for field_name in ("people", "entities"):
                    vals = fm.get(field_name, [])
                    if isinstance(vals, list):
                        referenced_names.update(str(v) for v in vals if v)
            except Exception:
                continue

    zero_reference_entities: list[dict[str, str]] = []
    for entity in entities:
        names = {entity.get("primary_name", "")}
        names.update(entity.get("aliases", []))
        names.discard("")

        if not names.intersection(referenced_names):
            zero_reference_entities.append(_entity_ref(entity))

    return zero_reference_entities


def _detect_candidate_items(entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Surface pending candidate entities/edges as neutral review questions."""
    issues: list[dict[str, Any]] = []
    for entity in entities:
        if entity.get("status") == "candidate":
            evidence = entity.get("evidence", [])
            if not isinstance(evidence, list):
                evidence = []
            reason = entity.get("reason") or "candidate awaits human review"
            issues.append(
                {
                    "type": "candidate_entity",
                    "severity": "low",
                    "entity_id": entity["id"],
                    "entity_ids": [entity["id"]],
                    "entity_refs": [_entity_ref(entity)],
                    "primary_name": entity.get("primary_name", ""),
                    "source": entity.get("source", "system"),
                    "status": "candidate",
                    "message": (
                        f"Candidate entity '{entity.get('primary_name', '')}' awaits "
                        "human review"
                    ),
                    "why": f"human review required before confirmation: {reason}",
                    "evidence_paths": sorted(dict.fromkeys(str(item) for item in evidence)),
                    "suggested_action": "review",
                }
            )

        for relationship in entity.get("relationships", []) or []:
            if relationship.get("status") != "candidate":
                continue
            evidence = relationship.get("evidence", [])
            if not isinstance(evidence, list):
                evidence = []
            issues.append(
                {
                    "type": "candidate_relationship",
                    "severity": "low",
                    "entity_id": entity["id"],
                    "entity_ids": [entity["id"], relationship.get("target", "")],
                    "entity_refs": _entity_refs_by_ids(
                        entities,
                        [entity["id"], relationship.get("target", "")],
                    ),
                    "relation": relationship.get("relation", ""),
                    "source": relationship.get("source", "system"),
                    "status": "candidate",
                    "message": (
                        f"Candidate relationship {entity.get('primary_name', entity['id'])} "
                        f"{relationship.get('relation', '')} "
                        f"{relationship.get('target', '')} awaits human review"
                    ),
                    "why": (
                        "human review required before confirmation: "
                        f"{relationship.get('reason') or 'candidate relationship'}"
                    ),
                    "evidence_paths": sorted(dict.fromkeys(str(item) for item in evidence)),
                    "suggested_action": "review",
                }
            )
    return issues


def _detect_incomplete_relationships(
    entities: list[dict[str, Any]],
    journals_dir: Path,
) -> list[dict[str, Any]]:
    """Detect entities frequently co-occurring without a relationship record."""
    from collections import Counter

    import yaml

    confirmed_entities = [
        entity for entity in entities if entity.get("status", "confirmed") == "confirmed"
    ]
    confirmed_ids = {entity["id"] for entity in confirmed_entities}

    # Build existing relationship pairs
    existing_pairs: set[frozenset[str]] = set()
    entity_by_name: dict[str, str] = {}
    for entity in confirmed_entities:
        entity_by_name[entity.get("primary_name", "")] = entity["id"]
        for rel in entity.get("relationships", []):
            if rel.get("status", "confirmed") != "confirmed":
                continue
            target = rel.get("target", "")
            if target not in confirmed_ids:
                continue
            existing_pairs.add(frozenset([entity["id"], target]))

    # Count co-occurrences in journal frontmatter people/entities fields
    co_occurrence: Counter[frozenset[str]] = Counter()
    co_occurrence_paths: dict[frozenset[str], list[str]] = {}

    if journals_dir.exists():
        for md_file in iter_journal_files(journals_dir):
            try:
                content = md_file.read_text(encoding="utf-8")
                if not content.startswith("---"):
                    continue
                end = content.find("---", 3)
                if end < 0:
                    continue
                fm_text = content[3:end]
                try:
                    fm = yaml.safe_load(fm_text) or {}
                except yaml.YAMLError:
                    continue
                names_in_entry: set[str] = set()
                for field_name in ("people", "entities"):
                    vals = fm.get(field_name, [])
                    if isinstance(vals, list):
                        names_in_entry.update(str(v) for v in vals if v)
                # Count pairwise co-occurrences
                names_list = sorted(names_in_entry)
                for i in range(len(names_list)):
                    for j in range(i + 1, len(names_list)):
                        pair = frozenset([names_list[i], names_list[j]])
                        co_occurrence[pair] += 1
                        rel_path = md_file.relative_to(journals_dir.parent).as_posix()
                        co_occurrence_paths.setdefault(pair, []).append(rel_path)
            except Exception:
                continue

    issues: list[dict[str, Any]] = []
    # Threshold: co-occur 3+ times without relationship
    for pair, count in co_occurrence.items():
        if count < 3:
            continue
        names = sorted(pair)
        # Check if there's already a relationship
        ids = [entity_by_name.get(n) for n in names]
        if all(ids):
            pair_ids = frozenset(ids)
            if pair_ids in existing_pairs:
                continue

        issues.append(
            {
                "type": "incomplete_relationship",
                "severity": "low",
                "entities": names,
                "entity_ids": ids,
                "entity_refs": _entity_refs_by_ids(entities, ids),
                "co_occurrence_count": count,
                "message": (
                    f"'{names[0]}' and '{names[1]}' co-occur in {count} journals "
                    "without an explicit relationship"
                ),
                "why": "co-occurred in journals without explicit relationship",
                "evidence_paths": sorted(dict.fromkeys(co_occurrence_paths.get(pair, []))),
                "suggested_action": "add_relationship",
            }
        )

    return issues


def _levenshtein(s1: str, s2: str) -> int:
    """Compute Levenshtein edit distance between two strings."""
    if len(s1) < len(s2):
        return _levenshtein(s2, s1)
    if len(s2) == 0:
        return len(s1)
    prev_row = list(range(len(s2) + 1))
    for i, c1 in enumerate(s1):
        curr_row = [i + 1]
        for j, c2 in enumerate(s2):
            insertions = prev_row[j + 1] + 1
            deletions = curr_row[j] + 1
            substitutions = prev_row[j] + (c1 != c2)
            curr_row.append(min(insertions, deletions, substitutions))
        prev_row = curr_row
    return prev_row[-1]


def _load_boost_decay(data: dict[str, Any] | None) -> dict[str, Any]:
    if data and isinstance(data.get("boost_decay"), dict):
        return dict(data["boost_decay"])
    return get_boost_decay_defaults()


def _empty_report() -> dict[str, Any]:
    return {
        "audit_date": date.today().isoformat(),
        "total_entities": 0,
        "issues": [],
        "summary": {"high": 0, "medium": 0, "low": 0},
        "facts": {"zero_journal_reference_entities": []},
        "fact_annotations": {
            "zero_journal_reference_entities": {
                "classification": "neutral_fact",
                "is_issue": False,
                "message": (
                    "Zero journal references are neutral facts for observability, "
                    "not an issue and not an action recommendation."
                ),
            }
        },
        "info": [],
        "boost_decay": get_boost_decay_defaults(),
    }


__all__ = [
    "audit_entity_graph",
    "count_confirmed_duplicate_names",
    "normalize_entity_name",
]
