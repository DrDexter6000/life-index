"""
Life Index - Structured Error Codes Module
==========================================
Provides structured error codes for Agent to take different strategies.

Error Code Format: E{module}{type}
- Module: 00=general, 01=file, 02=write, 03=search, 04=weather, 05=edit, 06=index, 07=web
- Type: 00-99 specific error types

**SSOT Note**: Error codes are documented in docs/API.md.
Keep synchronized when adding/modifying codes.

Usage:
    from lib.errors import ErrorCode, LifeIndexError, raise_error

    # Raise structured error
    raise LifeIndexError(
        ErrorCode.FILE_NOT_FOUND, "Journal file not found", {"path": "/path/to/file"}
    )

    # Or return JSON format
    return LifeIndexError(
        ErrorCode.WEATHER_API_FAILED, "Weather API timeout"
    ).to_json()
"""

from typing import Dict, Any, Optional

from .workflow_signals import RecoveryStrategy


class ErrorCode:
    """
    Error code definitions for Life Index.

    Format: E{module(2)}{type(2)}

    Modules:
        00 - General errors
        01 - File operations
        02 - Journal write operations
        03 - Search operations
        04 - Weather API
        05 - Journal edit operations
        06 - Index operations
        07 - Web GUI operations
    """

    # ========== General Errors (00xx) ==========
    UNKNOWN_ERROR = "E0000"
    INVALID_INPUT = "E0001"
    PERMISSION_DENIED = "E0002"
    CONFIG_ERROR = "E0003"
    LOCK_TIMEOUT = "E0005"
    LOCK_ACQUISITION_FAILED = "E0006"

    # ========== File Module (01xx) ==========
    FILE_NOT_FOUND = "E0100"
    FILE_ALREADY_EXISTS = "E0101"
    FILE_CORRUPTED = "E0102"
    PATH_INVALID = "E0103"
    PATH_TRAVERSAL_DETECTED = "E0104"
    DIRECTORY_NOT_FOUND = "E0105"

    # ========== Write Module (02xx) ==========
    WRITE_FAILED = "E0200"
    SEQUENCE_ERROR = "E0201"
    FRONTMATTER_INVALID = "E0202"
    CONTENT_EMPTY = "E0203"
    DATE_INVALID = "E0204"
    ATTACHMENT_COPY_FAILED = "E0205"
    FRAGMENT_KEY_CONFLICT = "E0206"
    PUBLISH_COLLISION = "E0207"
    # `fragment note`: the target or a basis is not what the caller said
    # (expect_id / basis id / quote mismatch; details says which).
    FRAGMENT_NOTE_MISMATCH = "E0208"
    # `fragment note` / `verify`: the file's notes region is malformed.
    FRAGMENT_NOTES_MALFORMED = "E0209"

    # ========== Search Module (03xx) ==========
    INDEX_NOT_FOUND = "E0300"
    SEARCH_FAILED = "E0301"
    QUERY_EMPTY = "E0302"
    NO_RESULTS = "E0303"

    # ========== Weather Module (04xx) ==========
    WEATHER_API_FAILED = "E0400"
    WEATHER_TIMEOUT = "E0401"
    LOCATION_NOT_FOUND = "E0402"
    WEATHER_PARSE_ERROR = "E0403"

    # ========== Edit Module (05xx) ==========
    JOURNAL_NOT_FOUND = "E0500"
    EDIT_CONFLICT = "E0501"
    FIELD_NOT_RECOGNIZED = "E0502"
    NO_CHANGES_SPECIFIED = "E0503"
    LOCATION_WEATHER_REQUIRED = "E0504"
    FRAGMENT_WORDS_IMMUTABLE = "E0505"

    # ========== Index Module (06xx) ==========
    INDEX_BUILD_FAILED = "E0600"
    INDEX_CORRUPTED = "E0601"
    VECTOR_STORE_ERROR = "E0602"
    FTS_INDEX_ERROR = "E0603"

    # ========== Web Module (07xx) ==========
    WEB_GENERAL_ERROR = "E0700"
    URL_DOWNLOAD_FAILED = "E0701"
    URL_CONTENT_TYPE_REJECTED = "E0702"
    LLM_PROVIDER_UNAVAILABLE = "E0703"
    LLM_EXTRACTION_FAILED = "E0704"
    GEOLOCATION_FAILED = "E0705"
    NOMINATIM_UNAVAILABLE = "E0706"
    WEB_DEPS_MISSING = "E0707"

    # ========== Digest Module (09xx) ==========
    # The day audit trail: `digest prepare` / `digest write` / `digest show` /
    # `digest pending`.
    DIGEST_SNAPSHOT_INCOMPLETE = "E0900"
    DIGEST_SNAPSHOT_STALE = "E0901"
    DIGEST_ALREADY_EXISTS = "E0902"
    DIGEST_PRECONDITION_FAILED = "E0903"
    DIGEST_QUOTE_INVALID = "E0904"
    DIGEST_FILE_INVALID = "E0905"
    DIGEST_NOT_FOUND = "E0906"
    DIGEST_REVISION_NOT_STORED = "E0907"
    DIGEST_ID_AMBIGUOUS = "E0908"
    DIGEST_LOOKUP_INCOMPLETE = "E0909"

    # ========== Steward Module (10xx) ==========
    # The user-owned standing document `alfred.md`: `steward show` /
    # `steward write` (docs/API.md, "Steward 模块").
    STEWARD_WRITE_CONFLICT = "E1000"
    STEWARD_FILE_INVALID = "E1001"
    STEWARD_ITEM_INVALID = "E1002"
    STEWARD_WITHDRAWN_INCOMPLETE = "E1003"


class LifeIndexError(Exception):
    """
    Structured exception for Life Index.

    Attributes:
        code: Error code from ErrorCode class
        message: Human-readable error message
        details: Additional context about the error
        suggestion: Optional suggestion for Agent/User

    Example:
        >>> error = LifeIndexError(
        ...     ErrorCode.WEATHER_API_FAILED,
        ...     "Weather API request failed",
        ...     {"location": "Lagos, Nigeria", "reason": "timeout"},
        ...     "Please manually input weather, or retry later"
        ... )
        >>> error.to_json()
        {
            "success": false,
            "error": {
                "code": "E0400",
                "message": "Weather API request failed",
                "details": {"location": "Lagos, Nigeria", "reason": "timeout"},
                "suggestion": "Please manually input weather, or retry later"
            }
        }
    """

    # Error recovery strategies for Agent
    RECOVERY_STRATEGIES = {
        # Weather errors: Skip weather, continue
        ErrorCode.WEATHER_API_FAILED: RecoveryStrategy.SKIP_OPTIONAL,
        ErrorCode.WEATHER_TIMEOUT: RecoveryStrategy.SKIP_OPTIONAL,
        ErrorCode.LOCATION_NOT_FOUND: RecoveryStrategy.ASK_USER,
        ErrorCode.WEATHER_PARSE_ERROR: RecoveryStrategy.SKIP_OPTIONAL,
        # File errors: Ask user or fail
        ErrorCode.FILE_NOT_FOUND: RecoveryStrategy.ASK_USER,
        ErrorCode.PATH_INVALID: RecoveryStrategy.FAIL,
        ErrorCode.PATH_TRAVERSAL_DETECTED: RecoveryStrategy.FAIL,
        # Write errors: Fail
        ErrorCode.WRITE_FAILED: RecoveryStrategy.FAIL,
        # Input errors: Ask user
        ErrorCode.INVALID_INPUT: RecoveryStrategy.ASK_USER,
        ErrorCode.CONTENT_EMPTY: RecoveryStrategy.ASK_USER,
        ErrorCode.DATE_INVALID: RecoveryStrategy.ASK_USER,
        ErrorCode.ATTACHMENT_COPY_FAILED: RecoveryStrategy.CONTINUE,
        ErrorCode.FRAGMENT_KEY_CONFLICT: RecoveryStrategy.ASK_USER,
        ErrorCode.PUBLISH_COLLISION: RecoveryStrategy.RETRY,
        # Edit errors: Ask user
        ErrorCode.JOURNAL_NOT_FOUND: RecoveryStrategy.ASK_USER,
        ErrorCode.NO_CHANGES_SPECIFIED: RecoveryStrategy.ASK_USER,
        ErrorCode.LOCATION_WEATHER_REQUIRED: RecoveryStrategy.ASK_USER,
        ErrorCode.FRAGMENT_WORDS_IMMUTABLE: RecoveryStrategy.ASK_USER,
        # Search errors: Continue degraded or return empty
        ErrorCode.INDEX_NOT_FOUND: RecoveryStrategy.CONTINUE,
        ErrorCode.NO_RESULTS: RecoveryStrategy.CONTINUE_EMPTY,
        ErrorCode.QUERY_EMPTY: RecoveryStrategy.ASK_USER,
        # Index errors: Continue degraded
        ErrorCode.VECTOR_STORE_ERROR: RecoveryStrategy.CONTINUE,
        ErrorCode.FTS_INDEX_ERROR: RecoveryStrategy.CONTINUE,
        # Lock errors: Retry or ask user
        ErrorCode.LOCK_TIMEOUT: RecoveryStrategy.RETRY,
        ErrorCode.LOCK_ACQUISITION_FAILED: RecoveryStrategy.RETRY,
        # Web errors
        ErrorCode.WEB_GENERAL_ERROR: RecoveryStrategy.ASK_USER,
        ErrorCode.URL_DOWNLOAD_FAILED: RecoveryStrategy.SKIP_OPTIONAL,
        ErrorCode.URL_CONTENT_TYPE_REJECTED: RecoveryStrategy.ASK_USER,
        ErrorCode.LLM_PROVIDER_UNAVAILABLE: RecoveryStrategy.SKIP_OPTIONAL,
        ErrorCode.LLM_EXTRACTION_FAILED: RecoveryStrategy.SKIP_OPTIONAL,
        ErrorCode.GEOLOCATION_FAILED: RecoveryStrategy.SKIP_OPTIONAL,
        ErrorCode.NOMINATIM_UNAVAILABLE: RecoveryStrategy.SKIP_OPTIONAL,
        ErrorCode.WEB_DEPS_MISSING: RecoveryStrategy.FAIL,
        # Digest errors: the day or the request must be re-read by the caller.
        ErrorCode.DIGEST_SNAPSHOT_INCOMPLETE: RecoveryStrategy.ASK_USER,
        ErrorCode.DIGEST_SNAPSHOT_STALE: RecoveryStrategy.ASK_USER,
        ErrorCode.DIGEST_ALREADY_EXISTS: RecoveryStrategy.ASK_USER,
        ErrorCode.DIGEST_PRECONDITION_FAILED: RecoveryStrategy.ASK_USER,
        ErrorCode.DIGEST_QUOTE_INVALID: RecoveryStrategy.ASK_USER,
        ErrorCode.DIGEST_FILE_INVALID: RecoveryStrategy.FAIL,
        ErrorCode.DIGEST_NOT_FOUND: RecoveryStrategy.ASK_USER,
        ErrorCode.DIGEST_REVISION_NOT_STORED: RecoveryStrategy.ASK_USER,
        ErrorCode.DIGEST_ID_AMBIGUOUS: RecoveryStrategy.ASK_USER,
        ErrorCode.DIGEST_LOOKUP_INCOMPLETE: RecoveryStrategy.ASK_USER,
        # Steward errors: the file or the request must be re-read by the caller.
        ErrorCode.STEWARD_WRITE_CONFLICT: RecoveryStrategy.ASK_USER,
        ErrorCode.STEWARD_FILE_INVALID: RecoveryStrategy.FAIL,
        ErrorCode.STEWARD_ITEM_INVALID: RecoveryStrategy.ASK_USER,
        ErrorCode.STEWARD_WITHDRAWN_INCOMPLETE: RecoveryStrategy.ASK_USER,
    }

    def __init__(
        self,
        code: str,
        message: str,
        details: Optional[Dict[str, Any]] = None,
        suggestion: Optional[str] = None,
    ):
        self.code = code
        self.message = message
        self.details = details or {}
        self.suggestion = suggestion
        super().__init__(message)

    @property
    def recovery_strategy(self) -> str:
        """Get the recommended recovery strategy for this error."""
        return self.RECOVERY_STRATEGIES.get(self.code, "ask_user")

    def to_json(self) -> Dict[str, Any]:
        """Convert to JSON format for Agent parsing."""
        error_obj: Dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "details": self.details,
            "recovery_strategy": self.recovery_strategy,
        }
        if self.suggestion:
            error_obj["suggestion"] = self.suggestion
        result: Dict[str, Any] = {
            "success": False,
            "error": error_obj,
        }
        return result

    def __str__(self) -> str:
        return f"[{self.code}] {self.message}"


# ========== Error Code Descriptions ==========
ERROR_DESCRIPTIONS = {
    # General
    ErrorCode.UNKNOWN_ERROR: "An unknown error occurred",
    ErrorCode.INVALID_INPUT: "Invalid input provided",
    ErrorCode.PERMISSION_DENIED: "Permission denied for operation",
    ErrorCode.CONFIG_ERROR: "Configuration error",
    ErrorCode.LOCK_TIMEOUT: "File lock acquisition timed out",
    ErrorCode.LOCK_ACQUISITION_FAILED: "Failed to acquire file lock",
    # File
    ErrorCode.FILE_NOT_FOUND: "File not found",
    ErrorCode.FILE_ALREADY_EXISTS: "File already exists",
    ErrorCode.FILE_CORRUPTED: "File is corrupted",
    ErrorCode.PATH_INVALID: "Invalid file path",
    ErrorCode.PATH_TRAVERSAL_DETECTED: "Path traversal attempt detected",
    ErrorCode.DIRECTORY_NOT_FOUND: "Directory not found",
    # Write
    ErrorCode.WRITE_FAILED: "Failed to write journal",
    ErrorCode.SEQUENCE_ERROR: "Failed to determine sequence number",
    ErrorCode.FRONTMATTER_INVALID: "Invalid frontmatter format",
    ErrorCode.CONTENT_EMPTY: "Content cannot be empty",
    ErrorCode.DATE_INVALID: "Invalid date format (expected YYYY-MM-DD)",
    ErrorCode.ATTACHMENT_COPY_FAILED: "Failed to copy attachment file",
    ErrorCode.FRAGMENT_KEY_CONFLICT: (
        "This fragment source channel/message_id is already stored with different text"
    ),
    ErrorCode.PUBLISH_COLLISION: (
        "Journal or fragment publish collided with existing files; nothing was overwritten"
    ),
    ErrorCode.FRAGMENT_NOTE_MISMATCH: (
        "The fragment or a note basis is not what the caller said (expect_id, basis id,"
        " or quote mismatch)"
    ),
    ErrorCode.FRAGMENT_NOTES_MALFORMED: (
        "The fragment's notes region is malformed; a note is never appended after it"
    ),
    # Search
    ErrorCode.INDEX_NOT_FOUND: "Search index not found",
    ErrorCode.SEARCH_FAILED: "Search operation failed",
    ErrorCode.QUERY_EMPTY: "Search query is empty",
    ErrorCode.NO_RESULTS: "No results found",
    # Weather
    ErrorCode.WEATHER_API_FAILED: "Weather API request failed",
    ErrorCode.WEATHER_TIMEOUT: "Weather API request timed out",
    ErrorCode.LOCATION_NOT_FOUND: "Location not found in weather service",
    ErrorCode.WEATHER_PARSE_ERROR: "Failed to parse weather data",
    # Edit
    ErrorCode.JOURNAL_NOT_FOUND: "Journal not found",
    ErrorCode.EDIT_CONFLICT: "Edit conflict detected",
    ErrorCode.FIELD_NOT_RECOGNIZED: "Field not recognized for editing",
    ErrorCode.NO_CHANGES_SPECIFIED: "No changes specified",
    ErrorCode.LOCATION_WEATHER_REQUIRED: "Location changes require weather update",
    ErrorCode.FRAGMENT_WORDS_IMMUTABLE: (
        "A fragment's own words cannot be edited; add a correction with `fragment note`"
    ),
    # Index
    ErrorCode.INDEX_BUILD_FAILED: "Failed to build index",
    ErrorCode.INDEX_CORRUPTED: "Index is corrupted",
    ErrorCode.VECTOR_STORE_ERROR: "Vector store error",
    ErrorCode.FTS_INDEX_ERROR: "FTS index error",
    # Web
    ErrorCode.WEB_GENERAL_ERROR: "Web GUI general error",
    ErrorCode.URL_DOWNLOAD_FAILED: "URL attachment download failed",
    ErrorCode.URL_CONTENT_TYPE_REJECTED: "URL file type not in allowed list",
    ErrorCode.LLM_PROVIDER_UNAVAILABLE: "All LLM providers unavailable",
    ErrorCode.LLM_EXTRACTION_FAILED: "LLM metadata extraction failed",
    ErrorCode.GEOLOCATION_FAILED: "Browser geolocation failed",
    ErrorCode.NOMINATIM_UNAVAILABLE: "Nominatim reverse geocoding failed",
    ErrorCode.WEB_DEPS_MISSING: "Web GUI dependencies not installed",
    # Digest
    ErrorCode.DIGEST_SNAPSHOT_INCOMPLETE: (
        "The day's fragments cannot be snapshotted completely (missing/malformed/duplicate id,"
        " unreadable file or folder); nothing was written"
    ),
    ErrorCode.DIGEST_SNAPSHOT_STALE: (
        "The day no longer matches the snapshot the caller echoed back; run digest prepare again"
    ),
    ErrorCode.DIGEST_ALREADY_EXISTS: (
        "A day digest already exists for this day (or appeared while publishing);"
        " nothing was overwritten"
    ),
    ErrorCode.DIGEST_PRECONDITION_FAILED: (
        "The existing day digest is not the revision the caller expected; nothing was written"
    ),
    ErrorCode.DIGEST_QUOTE_INVALID: (
        "A claimed quote in the digest body is not verbatim text of the cited fragment;"
        " nothing was written"
    ),
    ErrorCode.DIGEST_FILE_INVALID: (
        "An existing digest file is not a readable day digest and will not be rewritten"
    ),
    ErrorCode.DIGEST_NOT_FOUND: "No day digest exists for the requested day or id",
    ErrorCode.DIGEST_REVISION_NOT_STORED: (
        "The requested digest revision is not stored; nothing was changed"
    ),
    ErrorCode.DIGEST_ID_AMBIGUOUS: (
        "More than one day digest carries this id; nothing was guessed"
    ),
    ErrorCode.DIGEST_LOOKUP_INCOMPLETE: (
        "No day digest carries this id, but the archive scan could not read every"
        " digest file, so the answer is incomplete"
    ),
    # Steward
    ErrorCode.STEWARD_WRITE_CONFLICT: (
        "The standing document is not the version (or the state) this request expected;"
        " nothing was written"
    ),
    ErrorCode.STEWARD_FILE_INVALID: (
        "An existing standing document (or a standing document write request body) breaks the"
        " stored grammar and will not be rewritten"
    ),
    ErrorCode.STEWARD_ITEM_INVALID: (
        "A new or changed standing document item failed its source or identity check;"
        " nothing was written"
    ),
    ErrorCode.STEWARD_WITHDRAWN_INCOMPLETE: (
        "The request's withdrawn list does not exactly match the removed items;"
        " nothing was written"
    ),
}


def get_error_description(code: str) -> str:
    """Get human-readable description for an error code."""
    return ERROR_DESCRIPTIONS.get(code, "Unknown error")


def create_error_response(
    code: str,
    message: Optional[str] = None,
    details: Optional[Dict[str, Any]] = None,
    suggestion: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Create a standard error response without raising exception.

    Args:
        code: Error code from ErrorCode class
        message: Optional custom message (uses default if not provided)
        details: Optional details dict
        suggestion: Optional suggestion for user

    Returns:
        Standard error JSON response
    """
    if message is None:
        message = get_error_description(code)

    return LifeIndexError(code, message, details, suggestion).to_json()


def is_recoverable(code: str) -> bool:
    """
    Check if an error is recoverable (operation can continue).

    Recoverable errors:
    - Weather API failures (can skip weather)
    - No results (can return empty)
    - Degraded attachment or index failures (can continue with targeted remediation)

    Non-recoverable errors:
    - Permission denied
    - Path traversal
    - Write failures
    """
    strategy = LifeIndexError.RECOVERY_STRATEGIES.get(code, RecoveryStrategy.ASK_USER)
    return strategy in (
        RecoveryStrategy.SKIP_OPTIONAL,
        RecoveryStrategy.CONTINUE,
        RecoveryStrategy.CONTINUE_EMPTY,
    )


class DayBoundaryConfigError(ValueError):
    """The ``digest.day_boundary`` setting is not a canonical ``HH:MM`` time.

    ``value`` is the setting exactly as the config file carried it, so the
    caller can report it without re-reading the file.
    """

    def __init__(self, value: Any, config_file: str):
        super().__init__(
            f"digest.day_boundary must be a quoted HH:MM time between 00:00 and 23:59,"
            f" got {value!r} in {config_file}"
        )
        self.value = value
        self.config_file = config_file
