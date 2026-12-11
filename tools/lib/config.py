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

import yaml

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
        "LIFE_INDEX_LLM_API_KEY": ("llm", "api_key"),
        "LIFE_INDEX_LLM_BASE_URL": ("llm", "base_url"),
        "LIFE_INDEX_LLM_MODEL": ("llm", "model"),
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
    """Get default location from config or use code default."""
    return (
        USER_CONFIG.get("defaults", {}).get("location")
        or os.environ.get("LIFE_INDEX_DEFAULT_LOCATION")
        or "Chongqing, China"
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
# LLM Configuration
# =============================================================================


def get_llm_config() -> Dict[str, str]:
    """Get LLM configuration with env > config file > defaults priority."""
    llm_config = USER_CONFIG.get("llm", {})
    api_key_env = os.environ.get("LIFE_INDEX_LLM_API_KEY", "").strip()
    base_url_env = os.environ.get("LIFE_INDEX_LLM_BASE_URL", "").strip()
    model_env = os.environ.get("LIFE_INDEX_LLM_MODEL", "").strip()
    return {
        "api_key": api_key_env or str(llm_config.get("api_key") or "").strip(),
        "base_url": str(
            base_url_env or llm_config.get("base_url") or "https://api.openai.com/v1"
        ).strip(),
        "model": str(model_env or llm_config.get("model") or "gpt-4o-mini").strip(),
    }


def save_llm_config(*, api_key: str, base_url: str, model: str) -> None:
    """Persist LLM configuration into user config.yaml."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    existing = _load_yaml_config(CONFIG_FILE)
    existing["llm"] = {
        "api_key": str(api_key).strip(),
        "base_url": str(base_url).strip(),
        "model": str(model).strip(),
    }
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        yaml.safe_dump(existing, f, allow_unicode=True, sort_keys=False)
    reload_user_config()


def save_default_location(location: str) -> None:
    """Persist default location into user config.yaml."""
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

# The digest day boundary: wall-clock hours that still belong to the previous
# day. The rule is stated in ``docs/ARCHITECTURE.md`` (*Day attribution and
# ordering*); the setting key is documented in ``docs/API.md``.
DEFAULT_DAY_BOUNDARY = "04:00"

_DAY_BOUNDARY_RE = re.compile(r"^([0-9]{1,2}):([0-9]{2})$")
_DAY_BOUNDARY_MAX_HOUR = 23
_DAY_BOUNDARY_MAX_MINUTE = 59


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


def get_day_boundary() -> str:
    """The configured digest day boundary as canonical ``HH:MM``.

    Stateless: the config file is resolved through :func:`get_config_file`
    and re-read on every call, so a setting changed after this process
    imported the module is seen. There is no environment override and no
    process cache — the user config file is the one authority.

    Defaults to ``DEFAULT_DAY_BOUNDARY`` when the key is absent. A value that
    is not a ``HH:MM`` time between ``00:00`` and ``23:59`` raises
    :class:`DayBoundaryConfigError`; ``H:MM`` is canonicalised to ``HH:MM``
    (so a config that says ``4:00`` means ``04:00``).
    """
    config_file = get_config_file()
    config = load_yaml_config(config_file)
    section = config.get("digest") if isinstance(config, dict) else None
    if section is None:
        return DEFAULT_DAY_BOUNDARY
    if not isinstance(section, dict):
        raise DayBoundaryConfigError(section, str(config_file))
    raw = section.get("day_boundary", DEFAULT_DAY_BOUNDARY)
    return canonical_day_boundary(raw, config_file=str(config_file))


def canonical_day_boundary(value: Any, *, config_file: str = "") -> str:
    """``value`` as canonical ``HH:MM``; raises :class:`DayBoundaryConfigError`.

    Shared by the config accessor and the digest commands' own validation so
    "what is a legal day boundary" has one implementation.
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
    # LLM
    "get_llm_config",
    "save_llm_config",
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
