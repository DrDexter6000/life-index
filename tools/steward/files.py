"""The steward stored form: placement, grammar, reading, rendering, publishing.

The rules implemented here are stated once in ``docs/ARCHITECTURE.md`` (*Steward
stored form*): one file ``alfred.md`` at the user-data-directory root, UTF-8
without BOM, LF only, exactly one trailing newline, a closed four-key
frontmatter block and five fixed sections. Every read goes through
:func:`read_steward_bytes` and every write through :func:`render_steward`
followed by :func:`verify_rendered_steward`, so a written steward file is
always one this module can read back.

A stored line that a hand edit produced is never repaired here: a list line
without an id and a source is a valid *bare line* (the hand-written way in),
anything else that breaks the item grammar is a named problem carrying its
1-based line number. Reading never refuses; ``steward write`` refuses and the
tool never rewrites a file it could not parse.

The previous version of the live file is published create-only under the data
root's ``.revisions/`` directory (its own frontmatter ``revision`` number names
the file; discovery never trusts the name). The publisher is steward-specific
on purpose: ``tools/lib/revisions.py`` owns journal-tree families and its
digest reader parses digest frontmatter, so a data-root family lives here
instead.
"""

from __future__ import annotations

import hashlib
import os
import re
from datetime import date as calendar_date
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from ..lib.c8_documents import DocumentSpec, STEWARD
from ..lib.errors import ErrorCode, LifeIndexError
from ..lib.frontmatter import (
    format_frontmatter,
    frontmatter_is_unreadable,
    is_frontmatter_delimiter_line,
    parse_frontmatter,
    rewrite_form,
    same_value,
)
from ..lib.journal_files import (
    JournalFileKind,
    is_live_fragment_path,
    iter_journal_files_of_kind,
)
from ..lib.journal_rewrite import normalize_lf
from ..lib.paths import get_user_data_dir
from ..lib.staging import fsync_directory, stage_bytes, unlink_quietly
from ..lib.workflow_signals import SideEffectExecutionStatus
from . import STEWARD_ENVELOPE_SCHEMA_VERSION, STEWARD_SCHEMA_VERSION

STEWARD_FILENAME = STEWARD_REL_PATH = STEWARD.filename
REVISIONS_DIRNAME = ".revisions"
REVISION_GLOB = f"{STEWARD.revision_prefix}.rev*.md"
STEWARD_REVISION_NAME_RE = STEWARD.revision_name_re

# The one separator: space + U+2937 + space. Chosen rare, like the digest
# marker pair 〔〕 (U+3014/U+3015), so ordinary prose never trips over it.
SEPARATOR = " \u2937 "
SEPARATOR_CHAR = "\u2937"

SECTION_ORDER = STEWARD.sections
ITEM_SECTIONS = frozenset(SECTION_ORDER) - STEWARD.prose_sections
PERSONA_SECTION = "persona"

_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
ITEM_ID_RE = re.compile(r"^[0-9a-f]{8}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_ITEM_HEAD_RE = re.compile(r"^([0-9a-f]{8})( |$)")
_FRAGMENT_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_HEXISH_RE = re.compile(r"^[0-9a-f]{8,64}$")
_POINTER_RE = re.compile(r"^→([0-9a-f]{8})$")
INFERRED_MARKER = "inferred"
HAND_MARKER = "hand"

_FRONTMATTER_KEYS = frozenset({"schema_version", "revision", "written_at", "body_sha256"})

# What a first write reports for the previous-revision side effect.
NO_PREVIOUS_REVISION = "first write has no previous revision"

_SEARCH_EXCLUSION_REASON = (
    "a steward document is never indexed (search, metadata cache, generated indexes)"
)

# ``show`` reports ``long: true`` past this reference line count (not a limit).
LONG_REFERENCE_LINES = STEWARD.long_reference


class StewardFileReadError(OSError):
    """The steward file's bytes could not be read at all (reported as E0200)."""


class InvalidStewardInput(ValueError):
    """One invalid steward command input field; ``details`` names it.

    A steward command reports it as ``E0001``; nothing is read or written on
    this path.
    """

    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.details = details or {}


# ---------------------------------------------------------------------------
# Placement
# ---------------------------------------------------------------------------


def steward_path(spec: DocumentSpec = STEWARD) -> Path:
    """The absolute path of the one steward file."""
    return get_user_data_dir() / spec.filename


def steward_revisions_dir() -> Path:
    """The data-root ``.revisions/`` directory holding steward revisions."""
    return get_user_data_dir() / REVISIONS_DIRNAME


def steward_revision_path(revision: int, spec: DocumentSpec = STEWARD) -> Path:
    """The path holding steward revision ``revision``.

    ``<data-root>/.revisions/alfred.rev<N>.md``. The name exists only to give
    create-only publication a target; discovery is by the ``revision`` the
    file's own frontmatter carries (:func:`read_steward_revisions`).
    """
    return steward_revisions_dir() / f"{spec.revision_prefix}.rev{revision}.md"


# ---------------------------------------------------------------------------
# Line grammar
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StewardItem:
    """One named item line: ``- <id> <text> ⤷ <source>``."""

    id: str
    section: str
    text: str
    line: int
    source: Mapping[str, Any]
    date: str | None = None


@dataclass(frozen=True)
class BareLine:
    """A hand-written list line without an id and a source: valid stored grammar.

    Bare lines never block reading or writing a stored file. A write request
    may not carry one: the steward adopts it (fresh id, ``hand`` source) or
    leaves it out — and a stored bare line that disappears is reported, never
    silently dropped. A list line whose head merely *looks* id-shaped but
    carries no source at all (``- deadbeef``, ``- 20261215 牙医复诊``) is also
    a bare line: hand-written text, not a broken item.
    """

    section: str
    line: int
    text: str


@dataclass(frozen=True)
class StewardBody:
    """The parsed body region of one steward file.

    ``duplicate_ids`` reports item ids that appear on more than one line — a
    defect of the *content*, not of the grammar: every line still parses, so
    these entries never reach ``problems`` and never block a write that fixes
    the duplication; ``steward show`` lists them in its response.
    """

    persona_lines: tuple[str, ...] = ()
    items: tuple[StewardItem, ...] = ()
    bare_lines: tuple[BareLine, ...] = ()
    problems: tuple[dict[str, Any], ...] = ()
    duplicate_ids: tuple[dict[str, Any], ...] = ()

    @property
    def valid(self) -> bool:
        return not self.problems

    def item_ids(self) -> set[str]:
        return {item.id for item in self.items}


def parse_source(source_part: str) -> tuple[dict[str, Any] | None, str | None]:
    """Parse one source zone; ``(source, problem-kind)`` — one of them is set.

    Match order: fragment triple (the quote is the line remainder and may
    contain the separator), the request-only pending form, the ``inferred`` /
    ``hand`` markers, the pointer. Anything else is a named problem.
    """
    parts = source_part.split(SEPARATOR)
    if len(parts) >= 3:
        fragment_id = parts[0]
        sha_slot = parts[1]
        quote = SEPARATOR.join(parts[2:])
        if _FRAGMENT_ID_RE.fullmatch(fragment_id) is None:
            return None, "bad_source"
        if sha_slot == "-":
            if not quote:
                return None, "bad_source"
            return {"kind": "pending", "fragment_id": fragment_id, "quote": quote}, None
        if SHA256_RE.fullmatch(sha_slot) is None:
            return None, "bad_source"
        if not quote:
            return None, "bad_source"
        return (
            {"kind": "fragment", "fragment_id": fragment_id, "sha256": sha_slot, "quote": quote},
            None,
        )
    if len(parts) == 2:
        # Two segments is never a legal source form. A hex-shaped head means
        # the writer aimed at the fragment triple with a broken id or sha; an
        # ordinary word means the text zone carried the separator.
        if _HEXISH_RE.fullmatch(parts[0]) is not None:
            return None, "bad_source"
        return None, "separator_in_text"
    token = parts[0]
    if token == INFERRED_MARKER:
        return {"kind": "inferred"}, None
    if token == HAND_MARKER:
        return {"kind": "hand"}, None
    pointer = _POINTER_RE.fullmatch(token)
    if pointer is not None:
        return {"kind": "pointer", "target_id": pointer.group(1)}, None
    return None, "bad_source"


def parse_item_line(
    line: str, section: str, line_no: int, spec: DocumentSpec = STEWARD, *, stored: bool = True
) -> StewardItem | BareLine | dict[str, Any]:
    """Parse one already right-stripped list line of an item section.

    ``(item | bare line | problem dict)`` — exactly one of the three. The
    problem carries the 1-based whole-file ``line`` number.
    """
    rest = line[2:]
    head = _ITEM_HEAD_RE.match(rest)
    sep = rest.find(SEPARATOR)
    if head is not None and (len(rest) == 8 or rest[8] == " "):
        item_id = head.group(1)
        if sep == 8:
            text = ""
            source_part = rest[8 + len(SEPARATOR) :]
        elif sep == -1:
            # The head merely looks id-shaped and the line carries no source
            # at all: hand-written text (``- 20261215 牙医复诊``), a bare
            # line, never a broken item.
            return BareLine(section=section, line=line_no, text=rest)
        else:
            text = rest[9:sep]
            source_part = rest[sep + len(SEPARATOR) :]
        if SEPARATOR_CHAR in text:
            return {
                "line": line_no,
                "kind": "separator_in_text",
                "detail": "the text zone carries the ⤷ character",
            }
        date = None
        if spec.has_date_slot:
            date, delimiter, source_part = source_part.partition(SEPARATOR)
            try:
                if not delimiter:
                    raise ValueError
                if date != "-" or stored:
                    if not _DATE_RE.fullmatch(date):
                        raise ValueError
                    calendar_date.fromisoformat(date)
            except ValueError:
                return {"line": line_no, "kind": "bad_date", "detail": date}
        source, problem = parse_source(source_part)
        if source is None:
            return {"line": line_no, "kind": problem, "detail": source_part}
        return StewardItem(
            id=item_id, section=section, text=text, line=line_no, source=source, date=date
        )
    if sep != -1:
        # The line imitates the sourced grammar but its head is not a valid
        # id: a named problem, never silently read as prose.
        first_token = rest.split(" ", 1)[0]
        return {
            "line": line_no,
            "kind": "bad_item_id",
            "detail": first_token,
        }
    return BareLine(section=section, line=line_no, text=rest)


def parse_body(
    body_text: str, *, first_line: int, stored: bool = True, spec: DocumentSpec = STEWARD
) -> StewardBody:
    """Parse one body region (already BOM-stripped and LF-normalized).

    ``first_line`` is the 1-based whole-file line number of the body's first
    line, so problems carry whole-file numbers. The ``persona`` section is
    free prose; the four item sections carry one item per list line; a list
    line without the sourced shape is a bare line, any other stray line is a
    named problem. Sections must appear exactly once, in the fixed order.

    ``stored`` marks a *stored file* parse: the ``-`` sha placeholder is a
    request-only form, so a stored file carrying it is a named problem
    (``pending_sha``). A ``steward write`` request parses with
    ``stored=False`` — the pending form is exactly how a caller hands the
    tool a quote to verify and stamp.
    """
    persona_lines: list[str] = []
    items: list[StewardItem] = []
    bare_lines: list[BareLine] = []
    problems: list[dict[str, Any]] = []
    seen: list[str] = []
    current: str | None = None

    for offset, raw_line in enumerate(normalize_lf(body_text).split("\n")):
        line_no = first_line + offset
        line = raw_line.rstrip()
        if line.startswith("## ") and line[3:] in spec.sections:
            name = line[3:]
            expected = spec.sections[len(seen)] if len(seen) < len(spec.sections) else None
            if name in seen:
                problems.append(
                    {
                        "line": line_no,
                        "kind": "duplicate_section",
                        "detail": name,
                    }
                )
            elif expected != name:
                problems.append(
                    {
                        "line": line_no,
                        "kind": "section_order",
                        "detail": f"expected {expected}" if expected else "all sections seen",
                    }
                )
            if name not in seen:
                seen.append(name)
            current = name
            continue
        if not line:
            continue
        if current is None:
            problems.append(
                {"line": line_no, "kind": "stray_line", "detail": "a line before the first heading"}
            )
            continue
        if current in spec.prose_sections:
            persona_lines.append(line)
            continue
        if not line.startswith("- "):
            problems.append({"line": line_no, "kind": "stray_line", "detail": line[:80]})
            continue
        parsed = parse_item_line(line, current, line_no, spec, stored=stored)
        if isinstance(parsed, StewardItem):
            items.append(parsed)
            if stored and parsed.source["kind"] == "pending":
                # The `-` sha placeholder is request-only form; storing it is
                # a named problem (the tool always stamps the real sha).
                problems.append(
                    {
                        "line": line_no,
                        "kind": "pending_sha",
                        "detail": parsed.id,
                    }
                )
        elif isinstance(parsed, BareLine):
            bare_lines.append(parsed)
        else:
            problems.append(parsed)

    for name in spec.sections:
        if name not in seen:
            problems.append({"line": first_line, "kind": "missing_section", "detail": name})

    lines_by_id: dict[str, list[int]] = {}
    for item in items:
        lines_by_id.setdefault(item.id, []).append(item.line)
    duplicate_ids = tuple(
        {
            "kind": "duplicate_id",
            "line": item_lines[0],
            "lines": item_lines,
            "detail": f"id {item_id} appears at lines {', '.join(str(n) for n in item_lines)}",
        }
        for item_id, item_lines in sorted(lines_by_id.items())
        if len(item_lines) > 1
    )
    return StewardBody(
        persona_lines=tuple(persona_lines),
        items=tuple(items),
        bare_lines=tuple(bare_lines),
        problems=tuple(problems),
        duplicate_ids=duplicate_ids,
    )


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StewardFile:
    """One existing steward file, read once.

    ``problems`` is empty exactly when the bytes are a well-formed steward
    file in canonical form; anything else is reported, never repaired.
    """

    path: Path
    rel_path: str
    raw: bytes
    file_sha256: str
    has_bom: bool
    crlf: bool
    metadata: dict[str, Any]
    body_region: bytes | None
    body: StewardBody
    schema_version: Any
    revision: Any
    written_at: Any
    body_sha256: Any
    problems: tuple[dict[str, Any], ...]
    duplicate_ids: tuple[dict[str, Any], ...]
    written_bytes_verified: bool | None

    @property
    def structure_valid(self) -> bool:
        return not self.problems

    @property
    def text(self) -> str | None:
        """The raw bytes decoded as UTF-8 (BOM and CRLF as stored)."""
        try:
            return self.raw.decode("utf-8")
        except UnicodeDecodeError:
            return None

    @property
    def line_count(self) -> int | None:
        text = self.text
        return None if text is None else len(text.splitlines())


def _split_frontmatter_block(raw: bytes) -> tuple[bytes, bytes] | None:
    """Split BOM-free raw bytes into (frontmatter block, body region).

    The block opens only when the shared opening rule reads one, and the
    closing delimiter is a whole line under the one shared delimiter rule —
    the same boundary the text parser sees. ``None`` when no closed block.
    """
    lines = raw.split(b"\n")
    try:
        if not lines or not is_frontmatter_delimiter_line(lines[0].decode("utf-8")):
            return None
    except UnicodeDecodeError:
        return None
    end = len(lines[0]) + 1
    for line in lines[1:]:
        end += len(line) + 1
        try:
            closed = is_frontmatter_delimiter_line(line.decode("utf-8"))
        except UnicodeDecodeError:
            continue
        if closed:
            return raw[:end], raw[end:]
    return None


def _frontmatter_problems(metadata: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The closed-key-set and per-field shape problems of one frontmatter."""
    problems: list[dict[str, Any]] = []
    for key in sorted(str(key) for key in metadata if str(key) not in _FRONTMATTER_KEYS):
        problems.append({"line": 1, "kind": "unexpected_field", "detail": key})
    for key in sorted(_FRONTMATTER_KEYS - {str(key) for key in metadata}):
        problems.append({"line": 1, "kind": "missing_field", "detail": key})
    schema_version = metadata.get("schema_version")
    if schema_version != STEWARD_SCHEMA_VERSION:
        problems.append({"line": 1, "kind": "bad_schema_version", "detail": str(schema_version)})
    revision = metadata.get("revision")
    if type(revision) is not int or revision < 1:
        problems.append({"line": 1, "kind": "bad_revision", "detail": str(revision)})
    if not isinstance(metadata.get("written_at"), str):
        problems.append({"line": 1, "kind": "bad_written_at", "detail": ""})
    if (
        not isinstance(metadata.get("body_sha256"), str)
        or SHA256_RE.fullmatch(str(metadata.get("body_sha256"))) is None
    ):
        problems.append({"line": 1, "kind": "bad_body_sha256", "detail": ""})
    return problems


def read_steward_bytes(
    raw: bytes, path: Path, *, rel_path: str | None = None, spec: DocumentSpec = STEWARD
) -> StewardFile:
    """Report what one steward file's already-read bytes are (no I/O).

    A leading BOM and CRLF line endings are tolerated *for parsing* and
    reported as facts (``has_bom`` / ``crlf``); the canonical tool write is
    always BOM-free LF, so either one also means the stored bytes were not
    written by the last tool write (``written_bytes_verified: false``).
    """
    file_sha256 = hashlib.sha256(raw).hexdigest()
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    crlf = b"\r\n" in raw or b"\r" in raw.replace(b"\r\n", b"")
    parse_view = raw[len(b"\xef\xbb\xbf") :] if has_bom else raw

    def _unreadable(kind: str) -> StewardFile:
        return StewardFile(
            path=path,
            rel_path=rel_path or spec.filename,
            raw=raw,
            file_sha256=file_sha256,
            has_bom=has_bom,
            crlf=crlf,
            metadata={},
            body_region=None,
            body=StewardBody(),
            schema_version=None,
            revision=None,
            written_at=None,
            body_sha256=None,
            problems=({"line": 1, "kind": kind, "detail": ""},),
            duplicate_ids=(),
            written_bytes_verified=None,
        )

    try:
        content = parse_view.decode("utf-8")
    except UnicodeDecodeError:
        return _unreadable("unreadable_file")

    split = _split_frontmatter_block(parse_view)
    if split is None:
        return _unreadable("unreadable_frontmatter")
    block, body_region = split
    if frontmatter_is_unreadable(content):
        return _unreadable("unreadable_frontmatter")
    metadata, _body_text = parse_frontmatter(content)
    problems = _frontmatter_problems(metadata)
    first_body_line = block.count(b"\n") + 1
    body = parse_body(body_region.decode("utf-8"), first_line=first_body_line, spec=spec)
    problems.extend(dict(problem) for problem in body.problems)

    body_sha256 = metadata.get("body_sha256")
    verified: bool | None = None
    if isinstance(body_sha256, str) and SHA256_RE.fullmatch(body_sha256) is not None:
        # The check runs on the body region as stored: CRLF (or any other
        # byte-level hand edit of the body) simply fails the comparison,
        # which is exactly the report a hand edit deserves.
        verified = hashlib.sha256(body_region).hexdigest() == body_sha256

    return StewardFile(
        path=path,
        rel_path=rel_path or spec.filename,
        raw=raw,
        file_sha256=file_sha256,
        has_bom=has_bom,
        crlf=crlf,
        metadata=dict(metadata),
        body_region=body_region,
        body=body,
        schema_version=metadata.get("schema_version"),
        revision=metadata.get("revision"),
        written_at=metadata.get("written_at"),
        body_sha256=body_sha256,
        problems=tuple(problems),
        duplicate_ids=body.duplicate_ids,
        written_bytes_verified=verified,
    )


def read_steward_file(spec: DocumentSpec = STEWARD) -> StewardFile | None:
    """Read the steward file once; ``None`` when it does not exist."""
    path = steward_path(spec)
    if not path.is_file():
        return None
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise StewardFileReadError(str(exc)) from exc
    return read_steward_bytes(raw, path, spec=spec)


# ---------------------------------------------------------------------------
# Rendering and self-checks
# ---------------------------------------------------------------------------


def canonical_body(body_text: str) -> str:
    """The canonical body text: LF, no trailing whitespace, no blank edges."""
    lines = [line.rstrip() for line in normalize_lf(body_text).split("\n")]
    while lines and lines[0] == "":
        lines.pop(0)
    while lines and lines[-1] == "":
        lines.pop()
    return "\n".join(lines)


def steward_body_region(body_text: str) -> bytes:
    """The exact body-region bytes a canonical write carries.

    Everything after the closing ``---`` delimiter line (that line's own
    ending belongs to the frontmatter block): the blank separator line, the
    canonical body, and the final newline. ``body_sha256`` is the sha256 of
    exactly these bytes.
    """
    return ("\n" + canonical_body(body_text) + "\n").encode("utf-8")


def steward_metadata(*, revision: int, written_at: str, body_region: bytes) -> dict[str, Any]:
    """The exact frontmatter mapping of one steward revision."""
    return {
        "schema_version": STEWARD_SCHEMA_VERSION,
        "revision": revision,
        "written_at": written_at,
        "body_sha256": hashlib.sha256(body_region).hexdigest(),
    }


def render_steward(metadata: Mapping[str, Any], body_text: str) -> bytes:
    """The exact bytes of one steward file: block, blank line, body, newline.

    The ``body_sha256`` key of ``metadata`` must already carry the sha256 of
    the body region these bytes will carry (``steward_metadata`` over
    ``steward_body_region`` computes it).
    """
    body = canonical_body(body_text)
    return (format_frontmatter(dict(metadata)) + "\n\n" + body + "\n").encode("utf-8")


def verify_rendered_steward(
    new_bytes: bytes, metadata: Mapping[str, Any], spec: DocumentSpec = STEWARD
) -> str | None:
    """Read the outgoing bytes back; ``None`` when they are the intended file.

    Otherwise a reason for ``E0202``: the block must split, be byte-identical
    to the block rendered from ``metadata``, read back type-sensitively as
    exactly that mapping, carry the recomputed body sha, and parse as a
    well-formed steward body.
    """
    split = _split_frontmatter_block(new_bytes)
    if split is None:
        return "no_frontmatter_block"
    block, body_region = split
    if block != (format_frontmatter(dict(metadata)) + "\n").encode("utf-8"):
        return "not_round_trippable"
    try:
        decoded = new_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return "not_round_trippable"
    parsed_metadata, _body_text = parse_frontmatter(decoded)
    if not same_value(parsed_metadata, rewrite_form(dict(metadata))):
        return "not_round_trippable"
    expected_sha = metadata.get("body_sha256")
    if hashlib.sha256(body_region).hexdigest() != expected_sha:
        return "not_round_trippable"
    body = parse_body(body_region.decode("utf-8"), first_line=block.count(b"\n") + 1, spec=spec)
    if body.problems:
        return "not_round_trippable"
    return None


# ---------------------------------------------------------------------------
# Stored revisions (data-root family; discovery by frontmatter, never by name)
# ---------------------------------------------------------------------------


class StewardRevisionConflict(RuntimeError):
    """A stored steward revision already exists with different bytes.

    Nothing is overwritten: the caller reports the conflict and leaves both
    the steward file and the stored revision untouched.
    """

    def __init__(self, revision_path: Path, revision: int):
        super().__init__(
            f"stored steward revision {revision} already exists with different bytes:"
            f" {revision_path}"
        )
        self.revision_path = revision_path
        self.revision = revision


def publish_steward_revision(
    previous_bytes: bytes, previous_revision: int, spec: DocumentSpec = STEWARD
) -> Path:
    """Publish ``previous_bytes`` as revision ``previous_revision``, create-only.

    A revision-name collision never blocks a write (ruling L1): when the
    primary name ``alfred.rev<N>.md`` already exists with different bytes,
    the previous bytes are stored create-only under the sha-suffixed name
    ``alfred.rev<N>.<first 12 hex of their sha256>.md`` — reused when that
    name exists with identical bytes, and a :class:`StewardRevisionConflict`
    only when even that name holds different bytes (a nameable, hand-crafted
    collision). Neither file is ever overwritten, and the live file is never
    touched here.
    """
    revision_path = steward_revision_path(previous_revision, spec)
    revision_path.parent.mkdir(parents=True, exist_ok=True)
    if revision_path.exists():
        if revision_path.read_bytes() == previous_bytes:
            return revision_path
        return _publish_suffixed_revision(previous_bytes, previous_revision, revision_path, spec)

    return _link_create_only(previous_bytes, previous_revision, revision_path, spec)


def _publish_suffixed_revision(
    previous_bytes: bytes, previous_revision: int, primary_path: Path, spec: DocumentSpec = STEWARD
) -> Path:
    """The collision branch: publish under the sha-suffixed name, create-only.

    The primary file at ``primary_path`` is never touched.
    """
    digest = hashlib.sha256(previous_bytes).hexdigest()
    suffixed_path = (
        primary_path.parent / f"{spec.revision_prefix}.rev{previous_revision}.{digest[:12]}.md"
    )
    return _link_create_only(previous_bytes, previous_revision, suffixed_path, spec)


def _link_create_only(
    previous_bytes: bytes, previous_revision: int, target: Path, spec: DocumentSpec = STEWARD
) -> Path:
    """Stage and ``os.link`` ``previous_bytes`` onto ``target``, create-only.

    A byte-identical existing target (a crash after the publish but before
    the replace) is reused, which makes the retry idempotent; any other bytes
    raise :class:`StewardRevisionConflict`.
    """
    if target.exists():
        if target.read_bytes() == previous_bytes:
            return target
        raise StewardRevisionConflict(target, previous_revision)

    temp_path = stage_bytes(target.parent, previous_bytes, prefix=f"{spec.temp_prefix}revision-")
    try:
        try:
            os.link(temp_path, target)
        except FileExistsError:
            # Another writer won the create-only race between our existence
            # check and the link; accept it only when it stored the same bytes.
            if target.read_bytes() != previous_bytes:
                raise StewardRevisionConflict(target, previous_revision) from None
    finally:
        unlink_quietly(temp_path)
    fsync_directory(target.parent)
    return target


@dataclass(frozen=True)
class StoredStewardRevision:
    """One stored steward revision file, read once."""

    revision: int
    path: Path
    raw: bytes
    file_sha256: str
    problems: tuple[dict[str, Any], ...] = field(default=())


def read_steward_revisions(spec: DocumentSpec = STEWARD) -> list[StoredStewardRevision]:
    """Every stored steward revision, each file read once.

    Only ``alfred.rev*.md`` files (primary and sha-suffixed collision names
    alike, matched through the one shared :data:`STEWARD_REVISION_NAME_RE`)
    whose own frontmatter carries an integer ``revision >= 1`` are listed,
    under that frontmatter number; the name's number is never trusted, and a
    file whose name disagrees with its frontmatter is listed with a
    ``revision_name_mismatch`` problem. Ordered by (stored revision, file
    name); two files may carry the same number and the caller reports that
    instead of picking one.
    """
    revision_dir = steward_revisions_dir()
    if not revision_dir.is_dir():
        return []
    rev_prefix = f"{spec.revision_prefix}.rev"
    try:
        candidates = sorted(
            entry
            for entry in revision_dir.iterdir()
            if entry.is_file() and entry.name.startswith(rev_prefix) and entry.name.endswith(".md")
        )
    except OSError:
        return []
    found: list[StoredStewardRevision] = []
    for candidate in candidates:
        try:
            raw = candidate.read_bytes()
        except OSError:
            continue
        name_match = spec.revision_name_re.fullmatch(candidate.name)
        file = read_steward_bytes(
            raw, candidate, rel_path=f"{REVISIONS_DIRNAME}/{candidate.name}", spec=spec
        )
        revision = file.revision
        if type(revision) is not int or revision < 1:
            continue
        problems = [dict(problem) for problem in file.problems]
        if name_match is not None and int(name_match.group(1)) != revision:
            problems.append(
                {
                    "line": 1,
                    "kind": "revision_name_mismatch",
                    "detail": f"name says {name_match.group(1)}, frontmatter says {revision}",
                }
            )
        found.append(
            StoredStewardRevision(
                revision=revision,
                path=candidate,
                raw=raw,
                file_sha256=file.file_sha256,
                problems=tuple(problems),
            )
        )
    return sorted(found, key=lambda item: (item.revision, item.path.name))


# ---------------------------------------------------------------------------
# Cited-fragment resolution (one honest pass, shared by show and write)
# ---------------------------------------------------------------------------


def _frontmatter_region(content: str) -> str:
    """The text of a canonical frontmatter block, or everything we have.

    Used only by the ``resolve_fragments`` fast path to scope its backslash
    check: an id could hide from a literal search only inside a double-quoted
    YAML escape, which lives in the frontmatter. Any shape the cheap scan
    cannot bound (CRLF, no closing delimiter, a delimiter at EOF)
    conservatively returns all the text, so the check over-parses and never
    under-parses.
    """
    if not content.startswith("---\n"):
        return content
    end = content.find("\n---\n")
    if end == -1:
        return content
    return content[: end + len("\n---\n")]


@dataclass(frozen=True)
class FragmentHit:
    """One live fragment file that carries a wanted id, as read in the pass."""

    path: Path
    rel_path: str
    sha256: str
    metadata: dict[str, Any]
    body: str


@dataclass(frozen=True)
class FragmentResolution:
    """The outcome of one pass: every hit per wanted id, plus pass facts."""

    hits: Mapping[str, list[FragmentHit]]
    complete: bool
    unreadable_paths: tuple[str, ...]
    files_seen: int
    files_read: int


def resolve_fragments(wanted_ids: set[str]) -> FragmentResolution:
    """Resolve fragment ids over the live fragments, in one read-only pass.

    ``journal get --id`` resolves ids the same way (a strict single pass over
    the candidate files; the metadata cache carries no id column and the FTS
    index stores no id, so no cheaper honest mechanism exists). Every live
    fragment file is opened once; only files carrying a wanted id are kept.
    A file or directory the pass cannot read is reported — a missing answer
    is never mistaken for a complete one.
    """
    wanted_bytes = [fragment_id.encode("ascii") for fragment_id in wanted_ids]
    hits: dict[str, list[FragmentHit]] = {fragment_id: [] for fragment_id in wanted_ids}
    walk_unreadable: list[Path] = []
    unreadable_paths: list[str] = []
    files_seen = 0
    files_read = 0
    journals_dir = get_user_data_dir() / "Journals"
    for path in iter_journal_files_of_kind(
        journals_dir, (JournalFileKind.FRAGMENT,), walk_unreadable
    ):
        files_seen += 1
        rel = path.relative_to(get_user_data_dir()).as_posix()
        # C8 citation resolution applies the same resolved-target guard as every
        # other fragment consumer: a fragment-named symlink to a digest (or a
        # derived index) is never the source of a verbatim quote.
        if not is_live_fragment_path(path, journals_dir):
            continue
        try:
            raw = path.read_bytes()
        except OSError:
            files_read += 1
            unreadable_paths.append(rel)
            continue
        files_read += 1
        try:
            content = raw.decode("utf-8")
        except UnicodeDecodeError:
            # Reported before anything else: an unreadable file keeps the
            # scan incomplete no matter what the fast path would say.
            unreadable_paths.append(rel)
            continue
        if not any(fragment_bytes in raw for fragment_bytes in wanted_bytes) and (
            "\\" not in _frontmatter_region(content)
        ):
            # Fast path, ahead of the YAML parse only: the id field can only
            # live in the frontmatter, and a double-quoted YAML escape (the
            # one way the literal bytes could miss it) always carries a
            # backslash. Neither is present, so no wanted id can be hiding
            # here. Completeness is untouched — the file was decoded, and a
            # decode failure above is still reported.
            continue
        metadata, body = parse_frontmatter(content)
        stored_id = metadata.get("id")
        if isinstance(stored_id, str) and stored_id in hits:
            hits[stored_id].append(
                FragmentHit(
                    path=path,
                    rel_path=rel,
                    sha256=hashlib.sha256(raw).hexdigest(),
                    metadata=metadata,
                    body=body,
                )
            )
    for path in walk_unreadable:
        unreadable_paths.append(path.relative_to(get_user_data_dir()).as_posix())
    return FragmentResolution(
        hits=hits,
        complete=not unreadable_paths,
        unreadable_paths=tuple(sorted(dict.fromkeys(unreadable_paths))),
        files_seen=files_seen,
        files_read=files_read,
    )


# ---------------------------------------------------------------------------
# Envelopes
# ---------------------------------------------------------------------------


def success_envelope(payload: Mapping[str, Any]) -> dict[str, Any]:
    """One success envelope: tool fields, ``error: null``, one version string."""
    envelope: dict[str, Any] = {
        "success": True,
        "schema_version": STEWARD_ENVELOPE_SCHEMA_VERSION,
    }
    envelope.update(payload)
    envelope["error"] = None
    return envelope


def error_envelope(
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    suggestion: str | None = None,
) -> dict[str, Any]:
    """One error envelope carrying the shared schema version."""
    error = LifeIndexError(code, message, details, suggestion).to_json()
    return {
        "success": False,
        "schema_version": STEWARD_ENVELOPE_SCHEMA_VERSION,
        "error": error["error"],
    }


def side_effect(
    name: str,
    *,
    phase: str,
    status: SideEffectExecutionStatus,
    blocking: bool,
    reason: str | None = None,
) -> dict[str, Any]:
    """One machine-readable execution fact of a steward write."""
    record: dict[str, Any] = {
        "name": name,
        "phase": phase,
        "status": status,
        "blocking": blocking,
    }
    if reason is not None:
        record["reason"] = reason
    return record


def search_exclusion_side_effect() -> dict[str, Any]:
    """The one ``search_index`` record every steward write reports."""
    return side_effect(
        "search_index",
        phase="post_commit",
        status=SideEffectExecutionStatus.SKIPPED,
        blocking=False,
        reason=_SEARCH_EXCLUSION_REASON,
    )


def invalid_request_envelope(exc: InvalidStewardInput) -> dict[str, Any]:
    """The one ``E0001`` refusal for a shape-invalid steward payload."""
    return error_envelope(
        ErrorCode.INVALID_INPUT,
        str(exc),
        exc.details,
        "fix the named field and retry; nothing was written",
    )


__all__ = [
    "BareLine",
    "FragmentHit",
    "FragmentResolution",
    "HAND_MARKER",
    "INFERRED_MARKER",
    "InvalidStewardInput",
    "LONG_REFERENCE_LINES",
    "NO_PREVIOUS_REVISION",
    "PERSONA_SECTION",
    "ITEM_ID_RE",
    "SECTION_ORDER",
    "SEPARATOR",
    "SHA256_RE",
    "STEWARD_FILENAME",
    "STEWARD_REVISION_NAME_RE",
    "STEWARD_REL_PATH",
    "STEWARD_SCHEMA_VERSION",
    "StewardBody",
    "StewardFile",
    "StewardFileReadError",
    "StewardItem",
    "StewardRevisionConflict",
    "StoredStewardRevision",
    "canonical_body",
    "error_envelope",
    "invalid_request_envelope",
    "steward_body_region",
    "parse_body",
    "parse_item_line",
    "parse_source",
    "publish_steward_revision",
    "read_steward_bytes",
    "read_steward_file",
    "read_steward_revisions",
    "render_steward",
    "resolve_fragments",
    "search_exclusion_side_effect",
    "side_effect",
    "steward_metadata",
    "steward_path",
    "steward_revision_path",
    "steward_revisions_dir",
    "success_envelope",
    "verify_rendered_steward",
]
