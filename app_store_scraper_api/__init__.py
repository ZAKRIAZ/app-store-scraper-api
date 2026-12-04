"""Python client and CLI for the App Store Scraper actor on Apify.

The actor (https://apify.com/flash_scraper/app-store-scraper) returns Apple App Store keyword
search results, top charts and recent customer reviews as flat rows. This package starts it
with your own Apify API token (APIFY_TOKEN); Apify bills the run to your Apify account.
"""
__version__ = "0.1.0"

from .client import (  # noqa: E402
    ACTOR_ID,
    ACTOR_URL,
    APP_COLUMNS,
    CHARTS,
    ENTITIES,
    GENRES,
    REVIEW_COLUMNS,
    ApifyError,
    AppStoreScraper,
    RunFailedError,
    SeenStore,
    build_input,
    filter_new,
    has_source,
    review_rows,
    row_key,
    validate_input,
    write_csv,
    write_json,
    write_jsonl,
)

__all__ = [
    "ACTOR_ID",
    "ACTOR_URL",
    "APP_COLUMNS",
    "CHARTS",
    "ENTITIES",
    "GENRES",
    "REVIEW_COLUMNS",
    "ApifyError",
    "AppStoreScraper",
    "RunFailedError",
    "SeenStore",
    "build_input",
    "filter_new",
    "has_source",
    "review_rows",
    "row_key",
    "validate_input",
    "write_csv",
    "write_json",
    "write_jsonl",
    "__version__",
]
