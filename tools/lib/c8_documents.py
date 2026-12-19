"""Registered C8 standing documents and their storage contracts."""

import argparse
import json
import re
from dataclasses import dataclass
from functools import cached_property
from types import MappingProxyType
from typing import Any, Dict, cast

from .errors import ErrorCode
from .stdin_text import read_stdin_utf8


@dataclass(frozen=True)
class DocumentSpec:
    filename: str
    sections: tuple[str, ...]
    prose_sections: frozenset[str]
    has_date_slot: bool
    long_reference: int
    revision_prefix: str
    temp_prefix: str
    schema_version: str

    @cached_property
    def revision_name_re(self) -> re.Pattern[str]:
        return re.compile(
            rf"^{re.escape(self.revision_prefix)}\.rev(\d+)(?:\.[0-9a-f]{{12}})?\.md$"
        )


STEWARD = DocumentSpec(
    "alfred.md",
    ("persona", "about", "watch", "rules", "open"),
    frozenset({"persona"}),
    False,
    200,
    "alfred",
    ".steward-",
    "m16.steward.v1",
)
USER_PROFILE = DocumentSpec(
    "user_profile.md",
    ("identity", "preferences", "wellbeing", "focus"),
    frozenset(),
    True,
    80,
    "user_profile",
    ".user-profile-",
    "m16.user_profile.v1",
)
C8_DOCUMENTS = MappingProxyType({"steward": STEWARD, "user_profile": USER_PROFILE})


def is_document_revision(name: str) -> bool:
    return any(spec.revision_name_re.fullmatch(name) for spec in C8_DOCUMENTS.values())


def load_c8_payload(args: argparse.Namespace) -> Dict[str, Any]:
    """Read a C8 CLI JSON payload from --data ('-' = stdin, '@file' = file) or --data-file."""
    payload: Any
    if args.data is not None:
        if args.data == "-":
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


def c8_payload_error(
    args: argparse.Namespace,
    exc: Exception,
    schema_version: str = STEWARD.schema_version,
) -> Dict[str, Any]:
    """Build the E0001 / E0100 refusal envelope for a failed C8 payload load."""
    if isinstance(exc, FileNotFoundError):
        path = args.data_file or (args.data or "")[1:]
        code = ErrorCode.FILE_NOT_FOUND
        message = f"文件未找到: {path}"
        details: Dict[str, Any] = {"path": path}
        suggestion = "check the payload path and retry; nothing was written"
    elif isinstance(exc, UnicodeDecodeError):
        code = ErrorCode.INVALID_INPUT
        message = f"stdin 不是合法 UTF-8：{exc}"
        details = {"field": "data"}
        suggestion = "pipe the payload as UTF-8 JSON; nothing was written"
    else:
        code = ErrorCode.INVALID_INPUT
        message = f"JSON解析错误: {exc}"
        details = {"raw_input": (args.data or "")[:200]}
        suggestion = "send one JSON object as the payload; nothing was written"
    return {
        "success": False,
        "schema_version": schema_version,
        "error": {
            "code": str(code),
            "message": message,
            "details": details,
            "suggestion": suggestion,
            "recovery_strategy": suggestion,
        },
    }
