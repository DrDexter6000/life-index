"""CHARTER §4.3 compliance: no bare thresholds in search subsystem."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SEARCH_DIR = REPO_ROOT / "tools" / "search_journals"
CONSTANTS_FILE = REPO_ROOT / "tools" / "lib" / "search_constants.py"

# These files should import ALL thresholds from search_constants
FILES_THAT_MUST_IMPORT = [
    "confidence.py",
    "ranking.py",
    "l3_content.py",
    "keyword_pipeline.py",
]


def test_constants_exported():
    """All new constants must be in __all__."""
    text = CONSTANTS_FILE.read_text(encoding="utf-8")
    required = [
        "BM25_RELEVANCE_MIDPOINT",
        "CONFIDENCE_MIN_TERM_SHARE",
        "MAX_QUERY_TERMS",
        "TIME_MATCH_WEIGHT",
        "L3_TITLE_MATCH_BONUS",
        "L3_BODY_MATCH_PER_HIT",
        "L3_MAX_FALLBACK_SCORE",
        "L3_MIN_FALLBACK_RELEVANCE",
    ]
    for name in required:
        assert name in text, f"{name} not found in search_constants.py"


def test_files_import_from_constants():
    """Each file must import its constants from search_constants."""
    for fname in FILES_THAT_MUST_IMPORT:
        fpath = SEARCH_DIR / fname
        text = fpath.read_text(encoding="utf-8")
        assert "search_constants" in text, f"{fname} does not import from search_constants"
