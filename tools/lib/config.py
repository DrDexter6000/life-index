"""
Life Index - Shared Configuration Module
=========================================
Core configuration loading and accessors.

Configuration Loading Priority:
1. Environment variables: LIFE_INDEX_* (highest)
2. User config file: ~/Documents/Life-Index/.life-index/config.yaml (middle)
3. Code defaults (lowest)

Note: Path definitions moved to paths.py, search config moved to search_config.py
This module re-exports them for backward compatibility.
"""

import os
import re
from typing import Any, Dict

from .paths import (
    USER_DATA_DIR,
    PROJECT_ROOT,
    JOURNALS_DIR,
    BY_TOPIC_DIR,
    ATTACHMENTS_DIR,
    ABSTRACTS_DIR,
    CONFIG_DIR,
    CONFIG_FILE,
    ensure_dirs,
    JOURNAL_FILENAME_PATTERN,
    DATE_FORMAT,
    DATETIME_FORMAT,
    JOURNAL_TEMPLATE,
    get_journal_dir,
    get_next_sequence,
    sanitize_filename,
    get_path_mappings,
    PATH_MAPPINGS,
    ValidationModeDataDirError,
    enforce_validation_mode_data_dir,
    normalize_path,
    get_safe_path,
    get_index_prefixes,
    INDEX_PREFIXES,
    resolve_user_data_dir,
    resolve_journals_dir,
    # Round 13 Phase 0 lazy getters
    reset_path_cache,
    get_user_data_dir,
    get_journals_dir,
    get_index_dir,
    get_fts_db_path,
    get_vec_index_path,
    get_vec_meta_path,
    get_cache_dir,
    get_metadata_db_path,
    get_by_topic_dir,
    get_attachments_dir,
    get_config_dir,
    get_config_file,
)

from .search_config import (
    get_search_config,
    get_search_weights,
    save_search_weights,
    get_search_mode,
    save_search_mode,
    FILE_LOCK_TIMEOUT_DEFAULT,
    FILE_LOCK_TIMEOUT_REBUILD,
    FILE_LOCK_TIMEOUT_FTS_ROW,
    EMBEDDING_MODEL,
    get_model_cache_dir,
)

from .yaml_utils import load_yaml_config, deep_merge

# =============================================================================
# Configuration Loading (Core)
# =============================================================================


def _get_env_config() -> Dict[str, Any]:
    """Load configuration from environment variables."""
    config: Dict[str, Any] = {}

    # Environment variable mappings
    env_mappings = {
        "LIFE_INDEX_DEFAULT_LOCATION": ("defaults", "location"),
        "LIFE_INDEX_WEATHER_API_URL": ("weather", "api_url"),
        "LIFE_INDEX_WEATHER_TIMEOUT": ("weather", "timeout_seconds"),
        "LIFE_INDEX_SEARCH_LEVEL": ("search", "default_level"),
        "LIFE_INDEX_LOG_LEVEL": ("logging", "level"),
    }

    for env_var, (section, key) in env_mappings.items():
        value = os.environ.get(env_var)
        if value:
            config.setdefault(section, {})[key] = value

    return config


def load_user_config() -> Dict[str, Any]:
    """
    Load user configuration with priority:
    1. Config file (highest)
    2. Environment variables
    3. Code defaults (handled by callers)
    """
    # Start with file config, then override with environment variables
    try:
        enforce_validation_mode_data_dir()
        file_config = load_yaml_config(CONFIG_FILE)
    except ValidationModeDataDirError:
        file_config = {}
    env_config = _get_env_config()

    return deep_merge(file_config, env_config)


def reload_user_config() -> Dict[str, Any]:
    """Reload user config from disk/environment and refresh module cache."""
    global USER_CONFIG
    USER_CONFIG = load_user_config()
    return USER_CONFIG


# =============================================================================
# Configuration Instance
# =============================================================================

USER_CONFIG = load_user_config()


# =============================================================================
# Default Values
# =============================================================================


def get_default_location() -> str:
    """Get the configured default location; empty string when unconfigured.

    Priority: ``config.yaml`` ``defaults.location`` (which the env var
    ``LIFE_INDEX_DEFAULT_LOCATION`` overrides via the merged env config),
    then the env var fallback, then no location at all — there is no
    hardcoded city default, and an empty default means ``write`` stores an
    empty location and skips the weather lookup.
    """
    return (
        USER_CONFIG.get("defaults", {}).get("location")
        or os.environ.get("LIFE_INDEX_DEFAULT_LOCATION")
        or ""
    )


DEFAULT_LOCATION = get_default_location()


# =============================================================================
# Weather API Configuration
# =============================================================================


def get_weather_config() -> Dict[str, Any]:
    """Get weather API configuration."""
    defaults = {
        "api_url": "https://api.open-meteo.com/v1/forecast",
        "archive_url": "https://archive-api.open-meteo.com/v1/archive",
        "timeout_seconds": 15,
        "allow_skip_on_failure": True,
    }
    return deep_merge(defaults, USER_CONFIG.get("weather", {}))


WEATHER_API_URL = get_weather_config()["api_url"]
WEATHER_ARCHIVE_URL = get_weather_config()["archive_url"]


# =============================================================================
# Default location persistence
# =============================================================================


def save_default_location(location: str) -> None:
    """Persist default location into user config.yaml."""
    # Lazy import: keep PyYAML off this module's cold-start import path.
    import yaml

    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    existing = _load_yaml_config(CONFIG_FILE)
    defaults = existing.get("defaults", {})
    defaults["location"] = str(location).strip()
    existing["defaults"] = defaults
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        yaml.safe_dump(existing, f, allow_unicode=True, sort_keys=False)
    reload_user_config()


# =============================================================================
# Digest configuration
# =============================================================================

# The digest day boundary is the natural calendar day: a day starts at
# ``00:00`` wall clock, with nothing still belonging to the previous day
# (docs/ARCHITECTURE.md, *Day attribution and ordering*). The configurable
# boundary was retired: stored digests keep recording the boundary they were
# written under and are read under it, but nothing reads a boundary from
# config anymore.
DEFAULT_DAY_BOUNDARY = "00:00"

# DayBoundaryConfigError lives in tools.lib.errors: this module is reloaded by
# callers that re-read configuration, and an exception class defined here would
# get a new identity on every reload, escaping `except` clauses bound earlier.
from .errors import DayBoundaryConfigError  # noqa: E402

_DAY_BOUNDARY_RE = re.compile(r"^([0-9]{1,2}):([0-9]{2})$")
_DAY_BOUNDARY_MAX_HOUR = 23
_DAY_BOUNDARY_MAX_MINUTE = 59


def get_day_boundary() -> str:
    """The digest day boundary; always the natural calendar day ``00:00``.

    The ``digest.day_boundary`` setting was retired: a leftover — even an
    invalid — ``digest.day_boundary`` key or ``digest`` section in config.yaml
    is ignored, and this never raises :class:`DayBoundaryConfigError`. What
    still validates boundaries is :func:`canonical_day_boundary`: the stored
    ``day_boundary`` of an existing digest (which every digest command reads
    that digest under) and the ``snapshot.day_boundary`` a ``digest write``
    payload echoes back.
    """
    return DEFAULT_DAY_BOUNDARY


def canonical_day_boundary(value: Any, *, config_file: str = "") -> str:
    """``value`` as canonical ``HH:MM``; raises :class:`DayBoundaryConfigError`.

    The one "what is a legal day boundary" rule. The config accessor is gone
    (the boundary is fixed to ``00:00``); this function stays for the digest
    commands' own validation of the stored ``day_boundary`` of an existing
    digest and the ``snapshot.day_boundary`` a write payload echoes back.
    """
    if isinstance(value, str):
        match = _DAY_BOUNDARY_RE.match(value)
        if match:
            hour = int(match.group(1))
            minute = int(match.group(2))
            if hour <= _DAY_BOUNDARY_MAX_HOUR and minute <= _DAY_BOUNDARY_MAX_MINUTE:
                return f"{hour:02d}:{minute:02d}"
    raise DayBoundaryConfigError(value, config_file)


# =============================================================================
# Re-exports for backward compatibility
# =============================================================================

# Backward-compatible aliases
_load_yaml_config = load_yaml_config
_deep_merge = deep_merge

__all__ = [
    # Config loading
    "load_user_config",
    "reload_user_config",
    "USER_CONFIG",
    "load_yaml_config",  # New name
    "deep_merge",  # New name
    "_load_yaml_config",  # Backward compat
    "_deep_merge",  # Backward compat
    # Default values
    "get_default_location",
    "DEFAULT_LOCATION",
    # Weather
    "get_weather_config",
    "WEATHER_API_URL",
    "WEATHER_ARCHIVE_URL",
    "save_default_location",
    # Digest
    "DEFAULT_DAY_BOUNDARY",
    "DayBoundaryConfigError",
    "canonical_day_boundary",
    "get_day_boundary",
    # Paths (re-exported from paths.py)
    "USER_DATA_DIR",
    "PROJECT_ROOT",
    "JOURNALS_DIR",
    "BY_TOPIC_DIR",
    "ATTACHMENTS_DIR",
    "ABSTRACTS_DIR",
    "CONFIG_DIR",
    "CONFIG_FILE",
    "ensure_dirs",
    "JOURNAL_FILENAME_PATTERN",
    "DATE_FORMAT",
    "DATETIME_FORMAT",
    "JOURNAL_TEMPLATE",
    "get_journal_dir",
    "get_next_sequence",
    "get_path_mappings",
    "PATH_MAPPINGS",
    "normalize_path",
    "get_safe_path",
    "get_index_prefixes",
    "INDEX_PREFIXES",
    "resolve_user_data_dir",
    "resolve_journals_dir",
    "sanitize_filename",
    # Lazy getters (Round 13 Phase 0, re-exported from paths.py)
    "reset_path_cache",
    "get_user_data_dir",
    "get_journals_dir",
    "get_index_dir",
    "get_fts_db_path",
    "get_vec_index_path",
    "get_vec_meta_path",
    "get_cache_dir",
    "get_metadata_db_path",
    "get_by_topic_dir",
    "get_attachments_dir",
    "get_config_dir",
    "get_config_file",
    # Search config (re-exported from search_config.py)
    "get_search_config",
    "get_search_weights",
    "save_search_weights",
    "get_search_mode",
    "save_search_mode",
    "FILE_LOCK_TIMEOUT_DEFAULT",
    "FILE_LOCK_TIMEOUT_REBUILD",
    "FILE_LOCK_TIMEOUT_FTS_ROW",
    "EMBEDDING_MODEL",
    "get_model_cache_dir",
]
