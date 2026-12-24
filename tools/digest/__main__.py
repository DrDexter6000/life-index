#!/usr/bin/env python3
"""Life Index - Digest Tool - CLI Entry Point.

Subcommands: ``pending`` (read-only work list), ``prepare`` (read-only
snapshot of one day), ``write`` (publish the day's digest), ``show``
(read-only: serve a stored digest or one stored earlier revision), ``list``
(read-only: paginated listing of the stored digests), ``candidates``
(read-only candidate pool for a day or a digest draft) and ``link`` (edit one
stored digest's ``related_entries``).

Every invocation prints exactly one JSON object on stdout and exits 0 on
success / 1 on a refusal. The dump falls back to ``ensure_ascii=True`` when the
console encoding cannot represent the payload (Windows GBK cannot carry ``〔``
``〕`` or a CJK body), so the output is always parseable JSON. The one emitter
lives in ``tools/lib/json_output.py`` (shared with the steward commands).
"""

import argparse
import json
import sys
from typing import Any, Dict, cast

from ..lib.config import ensure_dirs
from ..lib.errors import ErrorCode
from ..lib.help_fields import render_field_help
from ..lib.json_output import add_json_compat_flag, emit_json
from ..lib.stdin_text import read_stdin_utf8
from .candidates import (
    CANDIDATES_DEFAULT_LIMIT,
    CANDIDATES_LIMIT_MAX,
    CANDIDATES_LIMIT_MIN,
    candidates_all_missing,
    candidates_for_date,
    candidates_for_draft,
)
from .files import error_envelope
from .link import link_digest
from .list_digests import (
    DIGEST_LIST_DEFAULT_LIMIT,
    DIGEST_LIST_LIMIT_MAX,
    DIGEST_LIST_LIMIT_MIN,
    list_digests,
)
from .pending import pending_digests
from .prepare import prepare_day
from .show import show_digest
from .write import DIGEST_WRITE_FIELDS, write_digest


def _load_payload(args: argparse.Namespace) -> Dict[str, Any]:
    """Read the JSON payload from --data ('-' = stdin, '@file' = file) or --data-file."""
    payload: Any
    if args.data is not None:
        if args.data == "-":
            # Piped input is UTF-8; the text-mode stream would decode it with
            # the console code page (GBK) and store mojibake.
            payload = json.loads(read_stdin_utf8())
        elif args.data.startswith("@"):
            with open(args.data[1:], "r", encoding="utf-8") as handle:
                payload = json.load(handle)
        else:
            payload = json.loads(args.data)
    else:
        with open(args.data_file, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    return cast(Dict[str, Any], payload)


def _payload_error(args: argparse.Namespace, exc: Exception) -> Dict[str, Any]:
    """The E0001 (bad JSON / bad bytes) / E0100 (missing file) envelope of one load."""
    if isinstance(exc, FileNotFoundError):
        path = args.data_file or (args.data or "")[1:]
        return error_envelope(
            ErrorCode.FILE_NOT_FOUND,
            f"文件未找到: {path}",
            {"path": path},
            "check the payload path and retry; nothing was written",
        )
    if isinstance(exc, UnicodeDecodeError):
        return error_envelope(
            ErrorCode.INVALID_INPUT,
            f"stdin 不是合法 UTF-8：{exc}",
            {"field": "data"},
            "pipe the payload as UTF-8 JSON; nothing was written",
        )
    details: Dict[str, Any] = {"raw_input": (args.data or "")[:200]}
    return error_envelope(
        ErrorCode.INVALID_INPUT,
        f"JSON解析错误: {exc}",
        details,
        "send one JSON object as the payload; nothing was written",
    )


def _cmd_prepare(args: argparse.Namespace) -> int:
    """Execute digest prepare (read-only: no lock, no writes, no directories)."""
    result = prepare_day(args.date)
    emit_json(result)
    return 0 if result.get("success") else 1


def _cmd_write(args: argparse.Namespace) -> int:
    """Execute digest write."""
    ensure_dirs()
    try:
        data = _load_payload(args)
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
        # FileNotFoundError is an OSError; the shared helper reports it as E0100.
        emit_json(_payload_error(args, exc))
        return 1
    result = write_digest(data)
    emit_json(result)
    return 0 if result.get("success") else 1


def _cmd_show(args: argparse.Namespace) -> int:
    """Execute digest show (read-only: no lock, no writes, no directories)."""
    result = show_digest(date_text=args.date, id_text=args.id, revision_text=args.revision)
    emit_json(result)
    return 0 if result.get("success") else 1


def _cmd_list(args: argparse.Namespace) -> int:
    """Execute digest list (read-only: no lock, no writes, no directories)."""
    result = list_digests(
        limit=args.limit,
        offset=args.offset,
        date_from=args.date_from,
        date_to=args.date_to,
    )
    emit_json(result)
    return 0 if result.get("success") else 1


def _cmd_link(args: argparse.Namespace) -> int:
    """Execute digest link (write command, inside the journals lock)."""
    ensure_dirs()
    result = link_digest(
        date_text=args.date,
        add=args.add,
        remove=args.remove,
        expected_revision=args.expected_revision,
        expected_file_sha256=args.expected_file_sha256,
    )
    emit_json(result)
    return 0 if result.get("success") else 1


def _cmd_pending(args: argparse.Namespace) -> int:
    """Execute digest pending (read-only: no lock, no writes, no directories)."""
    result = pending_digests(args.range)
    emit_json(result)
    return 0 if result.get("success") else 1


def _selected_candidate_modes(args: argparse.Namespace) -> list[str]:
    """The mode flags this invocation selected (must be exactly one)."""
    flags = (
        ("--date", args.date is not None),
        ("--data", args.data is not None),
        ("--data-file", args.data_file is not None),
        ("--all-missing", bool(args.all_missing)),
    )
    return [name for name, selected in flags if selected]


def _cmd_candidates(args: argparse.Namespace) -> int:
    """Execute digest candidates (read-only: no lock, no writes, no directories)."""
    selected = _selected_candidate_modes(args)
    if len(selected) != 1:
        emit_json(
            error_envelope(
                ErrorCode.INVALID_INPUT,
                "exactly one of --date / --data / --data-file / --all-missing is required",
                {"selected": selected},
                "pass exactly one mode flag; nothing was read or written",
            )
        )
        return 1
    if args.limit is None or not (
        isinstance(args.limit, int) and CANDIDATES_LIMIT_MIN <= args.limit <= CANDIDATES_LIMIT_MAX
    ):
        emit_json(
            error_envelope(
                ErrorCode.INVALID_INPUT,
                "--limit must be an integer between 1 and 50",
                {"field": "limit", "value": args.limit},
                f"pass --limit as an integer in [{CANDIDATES_LIMIT_MIN}, {CANDIDATES_LIMIT_MAX}]",
            )
        )
        return 1
    mode = selected[0]
    if mode == "--all-missing":
        result = candidates_all_missing(limit=args.limit)
    elif mode == "--date":
        result = candidates_for_date(args.date, limit=args.limit)
    else:
        try:
            payload = _load_payload(args)
        except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
            # FileNotFoundError is an OSError; the shared helper reports it as E0100.
            emit_json(_payload_error(args, exc))
            return 1
        result = candidates_for_draft(payload, limit=args.limit)
    emit_json(result)
    return 0 if result.get("success") else 1


# The one runnable example, shared with the contract test that executes it:
# the exact line shown in `--help` must be the command the test runs.
PENDING_EXAMPLE = "life-index digest pending"

_PENDING_EPILOG = (
    "Read-only: the archive-wide work list. Days with raw fragments and no\n"
    "digest (pending), stored digests that no longer match their day (stale),\n"
    "fragments sitting in month folders their day's scan cannot see (misfiled).\n"
    "No lock, no writes, no directories.\n"
    "\n"
    "Fields worth reading in the response:\n"
    "    pending            days with an uncovered raw fragment and no digest;\n"
    "                       fragment_count is the day's snapshot-input count,\n"
    "                       raw_fragment_count the raw fragments on it;\n"
    "                       writable says whether digest write would accept\n"
    "                       the day now\n"
    "    stale              days whose stored digest differs from the day as it\n"
    "                       is now under that digest's own stored day_boundary;\n"
    "                       reasons use the same kinds as write's E0901\n"
    "    misfiled           fragments outside their attributed day's month\n"
    "                       folders; reported, never moved; a fragment covered\n"
    "                       by a legacy digest's own window says so in\n"
    "                       covered_by_legacy_digest\n"
    "    digest_problems    days whose digest file is not a readable day digest,\n"
    "                       is misplaced outside its canonical Journals/YYYY/MM/\n"
    "                       folder, or exists more than once for the day\n"
    '    current_day        the day "now" belongs to under the natural-day\n'
    "                       boundary 00:00\n"
    "    scan.complete      false means the answer is incomplete; unreadable_paths\n"
    "                       names what could not be read\n"
    "\n"
    "Examples:\n"
    f"    {PENDING_EXAMPLE}\n"
    "    life-index digest pending --range 2026-03-01..2026-03-31\n"
    "\n"
    "Refusals (exit 1, one JSON envelope; success exits 0):\n"
    "    E0001  --range is not A..B over calendar days, or A is after B\n"
)

_PREPARE_EPILOG = (
    "Read-only snapshot of one day: the fragments attributed to it, their byte\n"
    "fingerprints, and the day's existing digest if any. No lock, no writes, no\n"
    "directories. The returned snapshot is exactly what `digest write` accepts\n"
    "back; `fragments` is the reading material for the body.\n"
    "\n"
    "The day is scanned under the natural-day boundary 00:00, or under the\n"
    "existing digest's own stored day_boundary when one exists, so a rewrite\n"
    "echoes the precondition that digest actually needs.\n"
    "\n"
    "Fields worth reading in the response:\n"
    "    snapshot    send it back unchanged with digest write; complete must be\n"
    "                true; inputs carries {id, path, sha256} per fragment; existing\n"
    "                is the current digest's {id, revision, file_sha256} or null\n"
    "    fragments   one entry per fragment of the day, in day order; text is the\n"
    "                fragment's own words (notes split out), location / place /\n"
    "                weather are its stored factual fields, and sha256 is the\n"
    "                fingerprint digest write will precondition on\n"
    "    existing    information about the existing digest (or null); never a\n"
    "                precondition by itself\n"
    "    problems    what makes the day unwritable right now; non-empty means\n"
    "                digest write will refuse\n"
    "\n"
    "Example:\n"
    "    life-index digest prepare --date 2026-03-07\n"
    "\n"
    "Refusals (exit 1, one JSON envelope; success exits 0):\n"
    "    E0001  --date is not a real calendar day in YYYY-MM-DD form\n"
)

_WRITE_EPILOG = (
    "Publish (or rewrite) one day's digest from a snapshot returned by\n"
    "`digest prepare`. Write command, inside the journals lock: the digest file\n"
    "is created or replaced only when the day still matches the echoed snapshot\n"
    "and every claimed quote is verbatim.\n"
    "\n"
    "JSON payload fields (the accepted top-level keys; unknown keys are refused\n"
    "by name; id / revision / kind / level / schema_version / inputs / written_at\n"
    "are written by the tool and refused from a caller, as is written_by.note):\n"
    f"{render_field_help(DIGEST_WRITE_FIELDS)}\n"
    "\n"
    "Start from a `digest prepare` response: date names the day, body is the\n"
    "Markdown narrative, snapshot is prepare's snapshot echoed back unchanged.\n"
    "A first write stores day_boundary 00:00 (the natural day); a rewrite of an\n"
    "existing digest evaluates and records that digest's own stored boundary.\n"
    "To quote a fragment, end a blockquote's last line with the fragment id's\n"
    "first 8-32 hex characters in corner brackets; the words must be verbatim.\n"
    "\n"
    "Key response fields:\n"
    "    deduplicated            true when the identical write was already stored\n"
    "                            and nothing new was written\n"
    "    fragments_not_quoted    fragments of the day the body never quoted\n"
    "    unchecked_blockquotes   blockquotes without a source marker; they were\n"
    "                            stored but not quote-checked\n"
    "    unchecked_markers       valid source markers on prose lines outside\n"
    "                            quote claims (unverified prose references);\n"
    "                            stored and reported so the author knows they\n"
    "                            were not quote-checked, while an unresolved\n"
    "                            or ambiguous marker inside an actual\n"
    "                            blockquote fails the write\n"
    "\n"
    "Examples (the payload is long; file or stdin is the usual form):\n"
    "    life-index digest write --data @digest.json\n"
    "    life-index digest write --data - < digest.json\n"
    "\n"
    "Refusals (exit 1, one JSON envelope, error.code says which; success exits 0):\n"
    "    E0001  the payload is not JSON / not UTF-8, or a field is broken as named;\n"
    "           fix the named field and retry\n"
    "    E0100  the payload file (--data-file or --data @file) does not exist\n"
    "    E0005  the journals lock timed out; wait a moment and retry\n"
    "    E0905  the existing digest file is not a readable day digest; report it,\n"
    "           do not retry or repair automatically\n"
    "    E0902  a digest already exists for the day, or appeared while publishing;\n"
    "           nothing was overwritten; run digest prepare again and rewrite\n"
    "    E0903  the existing digest is not the revision this request expected; run\n"
    "           digest prepare again and rewrite from its snapshot\n"
    "    E0900  the day's fragments cannot be snapshotted completely; fix the named\n"
    "           fragment problems and prepare again\n"
    "    E0901  the day no longer matches the echoed snapshot; prepare again\n"
    "    E0904  a claimed quote failed its check (details.reason names it); quote\n"
    "           the fragment's words verbatim or drop the source marker\n"
    "    E0202  the existing frontmatter cannot be rewritten without loss; report it\n"
    "    E0200  a filesystem failure while staging or publishing; resolve it and\n"
    "           retry with the same snapshot\n"
)

_SHOW_EPILOG = (
    "Read-only: serve one stored day digest (or one stored earlier revision)\n"
    "with its claimed-quote report, the live day's staleness, and the fragments\n"
    "that reply to it. No lock, no writes, no directories. Select exactly one of\n"
    "--date / --id.\n"
    "\n"
    "Fields worth reading in the response:\n"
    "    digest      the served digest: id, revision, rel_path, body, and quotes;\n"
    "                each quote's verified is true / false / source_unknown /\n"
    "                source_ambiguous / source_missing, checked against the\n"
    "                fragments as they are now\n"
    "    related_entries  the digest's stored structural links, as stored\n"
    "    deleted_related_entries  those of them the user has deleted\n"
    "    backlinked_by    rel_paths whose related_entries point at this digest;\n"
    "                null when the relation index is missing or unreadable\n"
    "                (relation_index_status says ok / missing / unavailable);\n"
    "                consulted strictly read-only, never creates the index\n"
    "    backlinked_by_items  the same sources in the same order, each as\n"
    "                {rel_path, display_label, date, entry_kind}; display_label\n"
    "                is null for a digest source and for a source the metadata\n"
    "                cache does not hold; null exactly when backlinked_by is\n"
    "    revisions   stored earlier revisions with their own file_sha256\n"
    "    stale       whether the live day differs from the digest's inputs under\n"
    "                that digest's own stored day_boundary (stale_reasons names\n"
    "                the differences); null for a historical revision\n"
    "    replies     fragments whose reply_to names this digest, with the revision\n"
    "                each one answered\n"
    "\n"
    "Examples:\n"
    "    life-index digest show --date 2026-03-07\n"
    "    life-index digest show --id <digest id> --revision 1\n"
    "\n"
    "Refusals (exit 1, one JSON envelope; success exits 0):\n"
    "    E0001  the selector is missing or doubled, or --date/--id/--revision is\n"
    "           malformed\n"
    "    E0906  no digest exists for that day, or for that id\n"
    "    E0905  the digest file (or the requested revision) is not a readable day\n"
    "           digest, or two stored files claim the revision; report it, do not\n"
    "           repair\n"
    "    E0907  that revision was never stored; revisions_available lists what is\n"
    "    E0908  more than one digest carries this id; report the duplicates\n"
    "    E0909  no digest carries this id and the scan was incomplete; the answer\n"
    "           is unknown, not missing\n"
)

_LIST_EPILOG = (
    "Read-only: the stored day digests, newest day first. No lock, no writes, no\n"
    "directories, no SQLite; digests stay outside search and every index.\n"
    "\n"
    "Fields worth reading in the response:\n"
    "    total / has_more  total counts every digest inside the date range,\n"
    "                      before the --offset / --limit window\n"
    "    items             digest_id, rel_path, date, display_label (the title,\n"
    "                      else the body's first sentence), excerpt and abstract\n"
    "    scan              skipped names digest files that are not a readable\n"
    "                      current day digest; complete=false means a directory\n"
    "                      could not be listed, so the answer is partial\n"
    "\n"
    "Examples:\n"
    "    life-index digest list\n"
    "    life-index digest list --limit 10 --offset 10\n"
    "    life-index digest list --date-from 2026-03-01 --date-to 2026-03-31\n"
    "\n"
    "Refusals (exit 1, one JSON envelope; success exits 0):\n"
    "    E0001  --limit outside 1..200, a negative --offset, a date that is not a\n"
    "           real YYYY-MM-DD day, or --date-from after --date-to\n"
)

_LINK_EPILOG = (
    "Edit one stored day digest's related_entries links. Write command, inside\n"
    "the journals lock: metadata-only — only revision, written_at and\n"
    "related_entries change; the body bytes, inputs, day_boundary, written_by,\n"
    "descriptive fields and schema_version stay exactly as stored, and stale,\n"
    "legacy-boundary and legacy 10-field digests (without written_by) are all\n"
    "linkable. The day's fragments are never re-scanned.\n"
    "\n"
    "Rules:\n"
    "    --add paths must be canonical live targets (Journals/YYYY/MM/\n"
    "    life-index_YYYY-MM-DD_N.md or digest_YYYY-MM-DD.md), must exist on\n"
    "    disk, must not be the digest itself, and must not be a raw fragment\n"
    "    the digest already covers (a same-day structured journal is allowed);\n"
    "    --remove paths are never checked, so broken or legacy links stay\n"
    "    cleanable\n"
    "    both --add a b and --add a --add b work; a path in both --add and\n"
    "    --remove is refused; the final list is capped at 10 entries and is\n"
    "    never truncated automatically\n"
    "    an idempotent request (final list equals the stored list) writes\n"
    "    nothing, bumps no revision, and still refreshes the relation index\n"
    '    (revision_change_kind "none", deduplicated true)\n'
    "\n"
    "Fields worth reading in the response:\n"
    "    added / removed        what actually changed, in request order\n"
    "    related_entries        the final stored list\n"
    '    revision_change_kind   "relation_only" (real update) or "none"\n'
    "                           (idempotent no-op)\n"
    "    side_effects           revision_publish / journal_commit (commit), then\n"
    "                           legacy_indices, index_b and metadata_relations\n"
    "                           (post_commit, non-blocking)\n"
    "\n"
    "Examples:\n"
    "    life-index digest link --date 2026-03-07 --add <fragment-or-digest-rel-path>\n"
    "    life-index digest link --date 2026-03-07 --add A --add B --remove C\n"
    "    life-index digest link --date 2026-03-07 --remove Journals/2026/03/digest_2026-03-01.md\n"
    "\n"
    "Refusals (exit 1, one JSON envelope; success exits 0):\n"
    "    E0001  no --add/--remove, a path in both, a non-canonical or missing\n"
    "           --add target, a self-link, a covered raw fragment, or a final\n"
    "           list over 10 entries\n"
    "    E0906  no digest exists for that day\n"
    "    E0905  the digest file is not a readable day digest, or the day's\n"
    "           digest files conflict; report it, do not repair\n"
    "    E0900  the day's digest conflict scan could not list the whole archive;\n"
    "           the day is unknown, not editable\n"
    "    E0903  --expected-revision / --expected-file-sha256 do not match the\n"
    "           stored digest\n"
    "    E0202  the frontmatter cannot be rewritten without loss; report it\n"
    "    E0005  the journals lock timed out; wait a moment and retry\n"
    "    E0200  a filesystem failure while publishing; resolve it and retry\n"
)

_CANDIDATES_EPILOG = (
    "Read-only related-entry candidates over the unified cross-kind pool:\n"
    "historical journals AND admitted day digests, with raw fragments a live\n"
    "digest strictly covers folded out. No lock, no writes, no directories, no\n"
    "SQLite creation — a missing metadata cache is never built, the archive is\n"
    "scanned read-only instead. Select exactly one mode:\n"
    "\n"
    "Modes:\n"
    "    --date D          candidates for one stored day digest; excludes the\n"
    "                      digest itself, its stored related_entries and its own\n"
    "                      covered raw fragments; E0906 when the day has no\n"
    "                      digest, E0905 when the file is not a current valid\n"
    "                      day digest\n"
    "    --data JSON       pre-write lookup from a draft payload (same loader\n"
    "                      as digest write: inline JSON, '-' = stdin,\n"
    "                      '@file' = file); date required; excludes the draft's\n"
    "                      future digest path, the supplied related_entries and\n"
    "                      the raw fragments currently attributed to date\n"
    "    --data-file PATH  read the draft payload from a file\n"
    "    --all-missing     one compact item per admitted digest that has no\n"
    "                      related_entries yet (chronological): identity,\n"
    "                      evidence status and candidates — never body bytes,\n"
    "                      never the full inputs list\n"
    "\n"
    "Fields worth reading in the response:\n"
    "    candidates          scored rel_paths with score, evidence_score,\n"
    '                        entry_kind ("journal" | "digest") and\n'
    "                        score_breakdown; time-only candidates are never\n"
    "                        returned\n"
    '    evidence_status     "ok", or "insufficient_metadata" when the digest\n'
    "                        carries none of title/abstract/people/project/\n"
    "                        topic/tags (candidates stays empty)\n"
    "    scan / pool_counts  scan.complete=false means the answer is partial;\n"
    "                        pool_counts separates journals, fragments,\n"
    "                        digests and folded_fragments\n"
    "\n"
    "Examples:\n"
    "    life-index digest candidates --date 2026-03-07\n"
    '    life-index digest candidates --data \'{"date": "2026-03-07", "tags": ["熵"]}\'\n'
    "    life-index digest candidates --data-file draft.json\n"
    "    life-index digest candidates --all-missing\n"
    "\n"
    "Refusals (exit 1, one JSON envelope; success exits 0):\n"
    "    E0001  no mode flag or more than one, a non-calendar --date, a broken\n"
    "           payload, or --limit outside 1..50\n"
    "    E0100  the payload file (--data-file or --data @file) does not exist\n"
    "    E0906  no digest exists for that day\n"
    "    E0905  the day's digest file is not a current valid day digest;\n"
    "           report it, do not repair\n"
)


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        prog="life-index digest",
        description="Life Index - day digests (Host-Agent narrative over one day's fragments)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
    life-index digest pending
    life-index digest pending --range 2026-03-01..2026-03-31
    life-index digest prepare --date 2026-03-07
    life-index digest write --data @digest.json
    life-index digest show --date 2026-03-07
    life-index digest show --id <digest id> --revision 1
    life-index digest list --limit 10
    life-index digest link --date 2026-03-07 --add Journals/2026/03/life-index_2026-03-07_001.md
    life-index digest candidates --date 2026-03-07
        """,
    )
    add_json_compat_flag(parser)
    subparsers = parser.add_subparsers(dest="command", required=True)

    pending_parser = subparsers.add_parser(
        "pending",
        help="Read-only work list: days missing a digest, stale digests, misfiled fragments",
        description=(
            "Read-only work list: days missing a digest, stale digests, misfiled fragments."
        ),
        epilog=_PENDING_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    pending_parser.add_argument(
        "--range",
        help="Only report days inside A..B (inclusive calendar days, YYYY-MM-DD..YYYY-MM-DD)",
    )
    add_json_compat_flag(pending_parser)
    pending_parser.set_defaults(func=_cmd_pending)

    prepare_parser = subparsers.add_parser(
        "prepare",
        help="Read-only snapshot of one day: its fragments, fingerprints and existing digest",
        description=(
            "Read-only snapshot of one day: its fragments, fingerprints and existing digest."
        ),
        epilog=_PREPARE_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    prepare_parser.add_argument("--date", required=True, help="The day to prepare, YYYY-MM-DD")
    add_json_compat_flag(prepare_parser)
    prepare_parser.set_defaults(func=_cmd_prepare)

    write_parser = subparsers.add_parser(
        "write",
        help="Publish (or rewrite) the day digest from a prepare snapshot",
        description="Publish (or rewrite) the day digest from a prepare snapshot.",
        epilog=_WRITE_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    input_group = write_parser.add_mutually_exclusive_group(required=True)
    input_group.add_argument(
        "--data", help="JSON payload; '-' reads the payload from stdin, '@file' from a file"
    )
    input_group.add_argument("--data-file", help="Read the JSON payload from a file")
    add_json_compat_flag(write_parser)
    write_parser.set_defaults(func=_cmd_write)

    show_parser = subparsers.add_parser(
        "show",
        help="Read-only: serve one stored day digest (or one stored earlier revision)",
        description=("Read-only: serve one stored day digest (or one stored earlier revision)."),
        epilog=_SHOW_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    selector = show_parser.add_mutually_exclusive_group(required=True)
    selector.add_argument("--date", help="The digest's day, YYYY-MM-DD")
    selector.add_argument("--id", help="The digest's own 32-hex id")
    show_parser.add_argument(
        "--revision", help="Serve this stored revision instead of the live file (integer >= 1)"
    )
    add_json_compat_flag(show_parser)
    show_parser.set_defaults(func=_cmd_show)

    list_parser = subparsers.add_parser(
        "list",
        help="Read-only: paginated listing of the stored day digests, newest first",
        description="Read-only: paginated listing of the stored day digests, newest first.",
        epilog=_LIST_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    list_parser.add_argument(
        "--limit",
        type=int,
        default=DIGEST_LIST_DEFAULT_LIMIT,
        help=(
            f"Maximum items, {DIGEST_LIST_LIMIT_MIN}..{DIGEST_LIST_LIMIT_MAX}"
            f" (default {DIGEST_LIST_DEFAULT_LIMIT})"
        ),
    )
    list_parser.add_argument("--offset", type=int, default=0, help="Pagination offset, >= 0")
    list_parser.add_argument("--date-from", help="Earliest digest day, YYYY-MM-DD (inclusive)")
    list_parser.add_argument("--date-to", help="Latest digest day, YYYY-MM-DD (inclusive)")
    add_json_compat_flag(list_parser)
    list_parser.set_defaults(func=_cmd_list)

    link_parser = subparsers.add_parser(
        "link",
        help="Edit one stored day digest's related_entries links (metadata-only)",
        description=(
            "Edit one stored day digest's related_entries links"
            " (metadata-only, inside the journals lock)."
        ),
        epilog=_LINK_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    link_parser.add_argument("--date", required=True, help="The digest's day, YYYY-MM-DD")
    link_parser.add_argument(
        "--add",
        nargs="+",
        action="extend",
        default=[],
        metavar="PATH",
        help=(
            "A canonical live target to link (Journals/YYYY/MM/life-index"
            "_YYYY-MM-DD_N.md or digest_YYYY-MM-DD.md). Repeatable;"
            " space-separated values in one flag also work."
        ),
    )
    link_parser.add_argument(
        "--remove",
        nargs="+",
        action="extend",
        default=[],
        metavar="PATH",
        help=(
            "A stored link to remove; never validated against disk, so broken"
            " or legacy links stay cleanable. Repeatable."
        ),
    )
    link_parser.add_argument(
        "--expected-revision",
        help="Optimistic concurrency: refuse unless the stored revision equals N",
    )
    link_parser.add_argument(
        "--expected-file-sha256",
        help="Optimistic concurrency: refuse unless the stored file sha256 equals SHA",
    )
    add_json_compat_flag(link_parser)
    link_parser.set_defaults(func=_cmd_link)

    candidates_parser = subparsers.add_parser(
        "candidates",
        help=(
            "Read-only related-entry candidates over the unified cross-kind pool"
            " (journals + digests)"
        ),
        description=(
            "Read-only related-entry candidates over the unified cross-kind pool:"
            " historical journals and admitted day digests, with covered raw"
            " fragments folded. No lock, no writes, no directories, no SQLite"
            " creation."
        ),
        epilog=_CANDIDATES_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    candidates_parser.add_argument(
        "--date",
        help="Candidates for the stored day digest of DATE, YYYY-MM-DD",
    )
    candidates_parser.add_argument(
        "--data",
        help=(
            "Draft payload JSON for a pre-write lookup; '-' reads the payload"
            " from stdin, '@file' from a file"
        ),
    )
    candidates_parser.add_argument(
        "--data-file",
        help="Read the draft payload JSON from a file",
    )
    candidates_parser.add_argument(
        "--all-missing",
        action="store_true",
        help=(
            "One compact item per admitted digest that has no related_entries"
            " yet (chronological backfill prep)"
        ),
    )
    candidates_parser.add_argument(
        "--limit",
        type=int,
        default=CANDIDATES_DEFAULT_LIMIT,
        help=f"Maximum candidates per digest, 1..50 (default {CANDIDATES_DEFAULT_LIMIT})",
    )
    add_json_compat_flag(candidates_parser)
    candidates_parser.set_defaults(func=_cmd_candidates)

    args = parser.parse_args()
    if not getattr(args, "func", None):
        parser.error("a digest subcommand is required")
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
