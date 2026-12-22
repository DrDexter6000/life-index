"""Publish a user profile through the shared standing-document transaction."""

from typing import Any

from ..lib.c8_documents import USER_PROFILE
from ..steward.write import write_steward


def write_user_profile(data: Any, *, dry_run: bool = False) -> dict[str, Any]:
    return write_steward(data, USER_PROFILE, dry_run=dry_run)
