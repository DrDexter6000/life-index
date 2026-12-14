"""Registered C8 standing documents and their storage contracts."""

import re
from dataclasses import dataclass
from functools import cached_property
from types import MappingProxyType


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
