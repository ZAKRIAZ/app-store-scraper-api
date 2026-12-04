"""Dependency-free Python client for the App Store Scraper actor on Apify.

The actor (https://apify.com/flash_scraper/app-store-scraper) reads Apple's public iTunes
Search and Lookup API, the App Store top-chart RSS feeds and the public customer-review RSS
feed, and returns one flat row per app. This module starts it through the Apify REST API with
your own Apify API token, waits for the run and reads the rows:

1. ``POST /v2/actors/{actor}/runs``          start a run with your input
2. ``GET  /v2/actor-runs/{run_id}``          wait for it (``waitForFinish``, at most 60 s per call)
3. ``GET  /v2/datasets/{dataset_id}/items``  read the rows, page by page

Apify bills the run to the Apify account that owns the token. The token travels in the
``Authorization`` header only, never in a URL, and is never printed.
"""
from __future__ import annotations

import csv
import json
import os
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import IO, Any, Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Union

ACTOR_ID = "flash_scraper~app-store-scraper"
ACTOR_URL = "https://apify.com/flash_scraper/app-store-scraper"
API_BASE_URL = "https://api.apify.com/v2"
USER_AGENT = "app-store-scraper-api/0.1.0 (+https://apify.com/flash_scraper/app-store-scraper)"

# Values the actor's input schema accepts (read from its build 0.1.15, December 2026).
CHARTS = ("top_free", "top_paid", "top_grossing")
GENRES = (
    "all", "business", "finance", "health_fitness", "education", "productivity", "games",
    "shopping", "social_networking", "photo_video", "lifestyle", "entertainment", "travel",
    "food_drink", "medical", "utilities", "sports", "music", "news", "books", "reference",
    "navigation", "weather", "magazines_newspapers", "developer_tools", "graphics_design",
)
ENTITIES = ("software", "iPadSoftware")
MAX_ITEMS_LIMIT = 500
REVIEWS_PER_APP_LIMIT = 50
INPUT_FIELDS = (
    "searchTerms", "appIds", "chart", "genre", "country", "entity", "maxItems",
    "includeReviews", "reviewsPerApp", "fullDescription",
)

TERMINAL_STATUSES = frozenset({"SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"})
WAIT_FOR_FINISH_SECS = 60   # the API's maximum for one waitForFinish call

# Column order for CSV files. Keys not listed here are appended in the order they first appear.
APP_COLUMNS = [
    "chart_rank", "search_rank", "search_term", "track_id", "app_name", "developer", "category",
    "price", "formatted_price", "currency", "is_free", "avg_rating", "rating_count",
    "content_rating", "version", "release_date", "current_version_release_date",
    "min_os_version", "app_url", "developer_url", "developer_website", "bundle_id",
    "seller_name", "developer_id", "chart_name", "chart_genre", "search_matches", "source",
    "country", "scraped_at", "categories", "primary_genre_id", "genre_ids",
    "current_version_rating", "current_version_rating_count", "file_size_bytes", "languages",
    "advisories", "features", "icon_url", "description", "release_notes", "screenshot_urls",
    "ipad_screenshot_urls", "review_count_fetched", "reviews",
]
REVIEW_COLUMNS = [
    "country", "track_id", "app_name", "developer", "app_url", "review_id", "review_rating",
    "review_title", "review_body", "review_author", "review_app_version", "review_updated",
    "review_vote_sum", "review_vote_count", "scraped_at",
]


class ApifyError(RuntimeError):
    """The Apify API answered with an error, or could not be reached."""

    def __init__(self, message: str, status: Optional[int] = None,
                 error_type: Optional[str] = None) -> None:
        super().__init__(message)
        self.status = status
        self.error_type = error_type


class RunFailedError(ApifyError):
    """The run ended FAILED, ABORTED or TIMED-OUT.

    ``.run`` is the final run object and ``.items`` the rows the run had delivered before it
    ended (Apify bills delivered rows whatever the final status).
    """

    def __init__(self, run: Dict[str, Any], items: Optional[List[Dict[str, Any]]] = None) -> None:
        self.run = run
        self.items = list(items or [])
        status = run.get("status")
        message = run.get("statusMessage") or ""
        super().__init__(f"Actor run {run.get('id')} ended {status}"
                         + (f": {message}" if message else ""), error_type=status)


# -- input -----------------------------------------------------------------------------------

def _strings(values: Union[str, int, Sequence[Union[str, int]], None]) -> List[str]:
    if values is None:
        return []
    if isinstance(values, (str, int)) and not isinstance(values, bool):
        values = [values]
    return [str(v).strip() for v in values if str(v).strip()]


def _bounded_int(name: str, value: Any, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be a whole number, got {value!r}")
    if not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}, got {value}")
    return value


def build_input(
    search_terms: Union[str, Sequence[str], None] = None,
    app_ids: Union[str, int, Sequence[Union[str, int]], None] = None,
    chart: Optional[str] = None,
    genre: Optional[str] = None,
    country: Optional[str] = None,
    entity: Optional[str] = None,
    max_items: Optional[int] = None,
    include_reviews: Optional[bool] = None,
    reviews_per_app: Optional[int] = None,
    full_description: Optional[bool] = None,
) -> Dict[str, Any]:
    """Build the actor input. Arguments left as ``None`` are left out, so the actor's own
    defaults apply (country ``us``, ``maxItems`` 100, ``reviewsPerApp`` 20, ...).

    Send at least one of ``search_terms``, ``app_ids`` or ``chart``: an input with none of
    them makes the actor search ``photo editor`` as a sample.
    """
    run_input: Dict[str, Any] = {}
    terms = _strings(search_terms)
    if terms:
        run_input["searchTerms"] = terms
    ids = _strings(app_ids)
    if ids:
        run_input["appIds"] = ids
    if chart is not None and chart != "none":
        if chart not in CHARTS:
            raise ValueError(f"chart must be one of {', '.join(CHARTS)}, got {chart!r}")
        run_input["chart"] = chart
    if genre is not None:
        if genre not in GENRES:
            raise ValueError(f"genre must be one of {', '.join(GENRES)}, got {genre!r}")
        run_input["genre"] = genre
    if country is not None and str(country).strip():
        run_input["country"] = str(country).strip()
    if entity is not None:
        if entity not in ENTITIES:
            raise ValueError(f"entity must be one of {', '.join(ENTITIES)}, got {entity!r}")
        run_input["entity"] = entity
    if max_items is not None:
        run_input["maxItems"] = _bounded_int("max_items", max_items, 1, MAX_ITEMS_LIMIT)
    if include_reviews is not None:
        run_input["includeReviews"] = bool(include_reviews)
    if reviews_per_app is not None:
        run_input["reviewsPerApp"] = _bounded_int(
            "reviews_per_app", reviews_per_app, 1, REVIEWS_PER_APP_LIMIT)
    if full_description is not None:
        run_input["fullDescription"] = bool(full_description)
    return run_input


def validate_input(run_input: Any) -> List[str]:
    """Check a raw actor input (for example one read from a JSON file) against the actor's
    input schema before anything is run or billed.

    Raises ValueError for a value the schema refuses. Returns the names of fields the schema
    does not know; the actor ignores those, so a typo there is worth a warning.
    """
    if not isinstance(run_input, dict):
        raise ValueError("the actor input must be a JSON object")
    for key in ("searchTerms", "appIds"):
        value = run_input.get(key)
        if value is None:
            continue
        allowed = (str, int) if key == "appIds" else (str,)
        if not isinstance(value, list) or not all(
                isinstance(v, allowed) and not isinstance(v, bool) for v in value):
            raise ValueError(f"{key} must be a list of strings")
    for key, choices in (("chart", ("none",) + CHARTS), ("genre", GENRES), ("entity", ENTITIES)):
        value = run_input.get(key)
        if value is not None and value not in choices:
            raise ValueError(f"{key} must be one of {', '.join(choices)}, got {value!r}")
    if run_input.get("country") is not None and not isinstance(run_input["country"], str):
        raise ValueError("country must be a two-letter storefront code such as \"us\"")
    for key, high in (("maxItems", MAX_ITEMS_LIMIT), ("reviewsPerApp", REVIEWS_PER_APP_LIMIT)):
        if run_input.get(key) is not None:
            _bounded_int(key, run_input[key], 1, high)
    for key in ("includeReviews", "fullDescription"):
        if run_input.get(key) is not None and not isinstance(run_input[key], bool):
            raise ValueError(f"{key} must be true or false")
    return [key for key in run_input if key not in INPUT_FIELDS]


def has_source(run_input: Dict[str, Any]) -> bool:
    """True when the input names something to scrape: search terms, apps or a chart."""
    return bool(run_input.get("searchTerms") or run_input.get("appIds")
                or run_input.get("chart") not in (None, "none"))


# -- the API client --------------------------------------------------------------------------

class AppStoreScraper:
    """Run the App Store Scraper actor and read its rows.

    >>> scraper = AppStoreScraper()          # reads the APIFY_TOKEN environment variable
    >>> apps = scraper.search(["budget"], country="us", max_items=20)   # doctest: +SKIP

    Every call that starts a run is billed by Apify to the token's account.
    """

    def __init__(self, token: Optional[str] = None, *, actor_id: str = ACTOR_ID,
                 base_url: Optional[str] = None, request_timeout: float = 90.0,
                 retries: int = 3, sleep: Callable[[float], None] = time.sleep) -> None:
        token = (token or os.environ.get("APIFY_TOKEN") or "").strip()
        if not token:
            raise ApifyError(
                "No Apify API token. Set the APIFY_TOKEN environment variable (Apify Console > "
                "Settings > API & Integrations) or pass token=...")
        self._token = token
        self.actor_id = actor_id.strip().replace("/", "~")
        self.base_url = (base_url or os.environ.get("APIFY_API_BASE_URL")
                         or API_BASE_URL).rstrip("/")
        self.request_timeout = request_timeout
        self.retries = max(1, retries)
        self._sleep = sleep
        self.last_run: Optional[Dict[str, Any]] = None

    def __repr__(self) -> str:   # never shows the token
        return f"AppStoreScraper(actor_id={self.actor_id!r}, base_url={self.base_url!r})"

    # -- HTTP --------------------------------------------------------------------------------

    def _request(self, method: str, path: str, *, query: Optional[Dict[str, Any]] = None,
                 body: Any = None) -> Any:
        url = self.base_url + path
        params = {k: v for k, v in (query or {}).items() if v is not None}
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {"Authorization": f"Bearer {self._token}", "Accept": "application/json",
                   "User-Agent": USER_AGENT}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        # A POST is sent once: if its reply is lost, the run may have started anyway, and a
        # retry would start (and bill) a second run. GETs are safe to repeat.
        attempts = self.retries if method == "GET" else 1
        for attempt in range(1, attempts + 1):
            request = urllib.request.Request(url, data=data, method=method, headers=headers)
            try:
                with urllib.request.urlopen(request, timeout=self.request_timeout) as response:
                    raw = response.read()
            except urllib.error.HTTPError as exc:
                with exc:   # closes the error response
                    retry = (exc.code == 429 or exc.code >= 500) and attempt < attempts
                    error = None if retry else _api_error(method, path, exc)
                if error is not None:
                    raise error from None
                self._sleep(2 ** attempt)
                continue
            except OSError as exc:   # URLError, timeouts, connection resets
                if attempt < attempts:
                    self._sleep(2 ** attempt)
                    continue
                reason = getattr(exc, "reason", exc)
                raise ApifyError(
                    f"Could not reach the Apify API ({method} {path}): {reason}") from None
            if not raw.strip():
                return None
            try:
                return json.loads(raw.decode("utf-8"))
            except ValueError:
                raise ApifyError(
                    f"The Apify API sent a reply that is not JSON ({method} {path})") from None
        raise ApifyError(f"No reply from the Apify API ({method} {path})")   # pragma: no cover

    # -- runs --------------------------------------------------------------------------------

    def start(self, run_input: Dict[str, Any], *, max_total_charge_usd: Optional[float] = None,
              timeout_secs: Optional[int] = None, memory_mbytes: Optional[int] = None
              ) -> Dict[str, Any]:
        """Start a run and return the run object right away (status READY or RUNNING)."""
        query = {"maxTotalChargeUsd": max_total_charge_usd, "timeout": timeout_secs,
                 "memory": memory_mbytes}
        path = f"/actors/{urllib.parse.quote(self.actor_id, safe='~')}/runs"
        return _data(self._request("POST", path, query=query, body=run_input or {}),
                     "start the run")

    def wait(self, run_id: str, *, max_wait_secs: Optional[float] = None) -> Dict[str, Any]:
        """Wait until the run reaches a terminal status and return the final run object."""
        started = time.monotonic()
        while True:
            reply = self._request("GET", f"/actor-runs/{urllib.parse.quote(run_id)}",
                                  query={"waitForFinish": WAIT_FOR_FINISH_SECS})
            run = _data(reply, "read the run")
            if run.get("status") in TERMINAL_STATUSES:
                return run
            if max_wait_secs is not None and time.monotonic() - started >= max_wait_secs:
                raise ApifyError(
                    f"Run {run_id} is still {run.get('status')} after {max_wait_secs:g} s. It "
                    "keeps running on Apify; read its rows later with "
                    "iter_items(run['defaultDatasetId']).")
            self._sleep(1)

    def iter_items(self, dataset_id: str, *, page_size: int = 1000) -> Iterator[Dict[str, Any]]:
        """Yield every row of a dataset, reading ``page_size`` rows per request."""
        offset = 0
        while True:
            page = self._request("GET", f"/datasets/{urllib.parse.quote(dataset_id)}/items",
                                 query={"format": "json", "offset": offset, "limit": page_size})
            if not isinstance(page, list):
                raise ApifyError(f"Unexpected reply for dataset {dataset_id}: expected a list")
            for item in page:
                if isinstance(item, dict):
                    yield item
            if len(page) < page_size:
                return
            offset += len(page)

    def run(self, run_input: Dict[str, Any], *, max_total_charge_usd: Optional[float] = None,
            timeout_secs: Optional[int] = None, memory_mbytes: Optional[int] = None,
            max_wait_secs: Optional[float] = None) -> List[Dict[str, Any]]:
        """Start a run, wait for it and return its rows.

        The final run object is kept in ``self.last_run``; its ``statusMessage`` says why a
        run returned fewer rows than asked for. Raises RunFailedError when the run ends FAILED,
        ABORTED or TIMED-OUT, with the rows it delivered before that in ``exc.items``.
        """
        started = self.start(run_input, max_total_charge_usd=max_total_charge_usd,
                             timeout_secs=timeout_secs, memory_mbytes=memory_mbytes)
        run = self.wait(started["id"], max_wait_secs=max_wait_secs)
        self.last_run = run
        dataset_id = run.get("defaultDatasetId") or started.get("defaultDatasetId")
        if run.get("status") != "SUCCEEDED":
            items: List[Dict[str, Any]] = []
            if dataset_id:
                try:
                    items = list(self.iter_items(dataset_id))
                except ApifyError:
                    pass
            raise RunFailedError(run, items)
        return list(self.iter_items(dataset_id)) if dataset_id else []

    # -- shortcuts ---------------------------------------------------------------------------

    def search(self, terms: Union[str, Sequence[str]], *, country: Optional[str] = None,
               max_items: Optional[int] = None, ipad: bool = False,
               include_reviews: Optional[bool] = None, reviews_per_app: Optional[int] = None,
               full_description: Optional[bool] = None, **run_options: Any
               ) -> List[Dict[str, Any]]:
        """Keyword search. Each row carries ``search_term`` and ``search_rank``."""
        return self.run(build_input(
            search_terms=terms, country=country, max_items=max_items,
            entity="iPadSoftware" if ipad else None, include_reviews=include_reviews,
            reviews_per_app=reviews_per_app, full_description=full_description), **run_options)

    def top_chart(self, chart: str = "top_free", *, genre: str = "all",
                  country: Optional[str] = None, max_items: Optional[int] = None,
                  include_reviews: Optional[bool] = None, reviews_per_app: Optional[int] = None,
                  full_description: Optional[bool] = None, **run_options: Any
                  ) -> List[Dict[str, Any]]:
        """A ranked top chart (Apple lists at most 100 apps). Each row carries ``chart_rank``."""
        return self.run(build_input(
            chart=chart, genre=genre, country=country, max_items=max_items,
            include_reviews=include_reviews, reviews_per_app=reviews_per_app,
            full_description=full_description), **run_options)

    def apps(self, app_ids: Union[str, int, Sequence[Union[str, int]]], *,
             country: Optional[str] = None, max_items: Optional[int] = None,
             include_reviews: Optional[bool] = None, reviews_per_app: Optional[int] = None,
             full_description: Optional[bool] = None, **run_options: Any
             ) -> List[Dict[str, Any]]:
        """Named apps by App Store id, App Store URL or bundle id, in your order.

        ``max_items`` defaults to the number of apps named (at most 500), so the actor's own
        default of 100 does not cut a longer list.
        """
        ids = _strings(app_ids)
        if max_items is None:
            max_items = min(max(len(ids), 1), MAX_ITEMS_LIMIT)
        return self.run(build_input(
            app_ids=ids, country=country, max_items=max_items, include_reviews=include_reviews,
            reviews_per_app=reviews_per_app, full_description=full_description), **run_options)

    def reviews(self, app_ids: Union[str, int, Sequence[Union[str, int]]], *,
                country: Optional[str] = None, reviews_per_app: int = REVIEWS_PER_APP_LIMIT,
                **run_options: Any) -> List[Dict[str, Any]]:
        """The most recent reviews of the named apps, one dict per review (see review_rows).

        Billing is per app row; the reviews ride inside those rows.
        """
        rows = self.apps(app_ids, country=country, include_reviews=True,
                         reviews_per_app=reviews_per_app, **run_options)
        return review_rows(rows)


def _data(reply: Any, what: str) -> Dict[str, Any]:
    if not isinstance(reply, dict) or not isinstance(reply.get("data"), dict):
        raise ApifyError(f"Unexpected reply from the Apify API when trying to {what}")
    return reply["data"]


def _api_error(method: str, path: str, exc: urllib.error.HTTPError) -> ApifyError:
    error_type, message = None, ""
    try:
        body = json.loads(exc.read().decode("utf-8", "replace") or "{}")
        err = body.get("error") if isinstance(body, dict) else None
        if isinstance(err, dict):
            error_type = err.get("type")
            message = str(err.get("message") or "")
    except (ValueError, OSError):
        pass
    text = f"Apify API {method} {path} answered HTTP {exc.code}"
    if error_type:
        text += f" ({error_type})"
    if message:
        text += f": {message}"
    return ApifyError(text, status=exc.code, error_type=error_type)


# -- rows ------------------------------------------------------------------------------------

def review_rows(apps: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Turn app rows that carry a ``reviews`` array into one row per review."""
    out: List[Dict[str, Any]] = []
    for app in apps:
        for review in app.get("reviews") or []:
            if not isinstance(review, dict):
                continue
            out.append({
                "country": app.get("country"),
                "track_id": app.get("track_id"),
                "app_name": app.get("app_name"),
                "developer": app.get("developer"),
                "app_url": app.get("app_url"),
                "review_id": review.get("review_id"),
                "review_rating": review.get("rating"),
                "review_title": review.get("title"),
                "review_body": review.get("body"),
                "review_author": review.get("author"),
                "review_app_version": review.get("version"),
                "review_updated": review.get("updated"),
                "review_vote_sum": review.get("vote_sum"),
                "review_vote_count": review.get("vote_count"),
                "scraped_at": app.get("scraped_at"),
            })
    return out


def row_key(row: Dict[str, Any]) -> str:
    """Identity of a row within one storefront: a review by Apple's review id, an app by its
    App Store track id."""
    country = str(row.get("country") or "")
    if "review_id" in row or "review_rating" in row:
        ident = row.get("review_id") or "|".join(
            str(row.get(k) or "") for k in ("track_id", "review_updated", "review_author",
                                            "review_title"))
        return f"{country}:review:{ident}"
    ident = row.get("track_id") or row.get("app_url") or row.get("app_name") or ""
    return f"{country}:app:{ident}"


class SeenStore:
    """Remembers row keys between runs in a small JSON file, to keep only new rows."""

    def __init__(self, path: str, *, max_keys: int = 200_000) -> None:
        self.path = path
        self.max_keys = max_keys
        self.keys: List[str] = []
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                state = json.load(fh)
            keys = state.get("seen") if isinstance(state, dict) else None
            if not isinstance(keys, list):
                raise ValueError(f"{path} is not a state file written by this tool")
            self.keys = [str(k) for k in keys]
        self._seen = set(self.keys)

    def __len__(self) -> int:
        return len(self.keys)

    def select_new(self, rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Rows whose key was not seen before; marks them as seen (call save() to persist)."""
        new = []
        for row in rows:
            key = row_key(row)
            if key in self._seen:
                continue
            self._seen.add(key)
            self.keys.append(key)
            new.append(row)
        return new

    def save(self) -> None:
        """Write the keys (the newest ``max_keys`` of them) atomically."""
        keys = self.keys[-self.max_keys:]
        folder = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".seen-", suffix=".json", dir=folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"version": 1, "seen": keys}, fh)
            os.replace(tmp, self.path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise


def filter_new(rows: Iterable[Dict[str, Any]], state_path: str) -> List[Dict[str, Any]]:
    """Keep the rows that earlier calls with the same state file did not see, and remember
    them. A missing state file means nothing was seen yet, so every row is new."""
    store = SeenStore(state_path)
    new = store.select_new(rows)
    store.save()
    return new


# -- files -----------------------------------------------------------------------------------

_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _cell(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        if all(isinstance(v, (str, int, float)) and not isinstance(v, bool) for v in value):
            value = "; ".join(str(v) for v in value)
        else:
            value = json.dumps(value, ensure_ascii=False)
    elif isinstance(value, dict):
        value = json.dumps(value, ensure_ascii=False)
    if isinstance(value, str) and value.startswith(_FORMULA_START):
        # Text from the App Store (app names, reviews) must not run as a spreadsheet formula.
        return "'" + value
    return value


def _columns(rows: Sequence[Dict[str, Any]], preferred: Sequence[str]) -> List[str]:
    if not rows:
        return list(preferred)
    present: Dict[str, None] = {}
    for row in rows:
        for key in row:
            present.setdefault(key, None)
    head = [c for c in preferred if c in present]
    return head + [k for k in present if k not in head]


def write_csv(rows: Sequence[Dict[str, Any]], target: Union[str, IO[str]], *,
              columns: Optional[Sequence[str]] = None) -> None:
    """Write rows as CSV (UTF-8). Lists become "a; b; c", nested objects JSON, and text that
    starts with = + - @ gets a leading ' so spreadsheet apps show it instead of running it."""
    rows = list(rows)
    if columns is None:
        looks_like_reviews = bool(rows) and all("review_rating" in r for r in rows)
        columns = REVIEW_COLUMNS if looks_like_reviews else APP_COLUMNS
    header = _columns(rows, columns)

    def _write(fh: IO[str]) -> None:
        writer = csv.DictWriter(fh, fieldnames=header, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: _cell(row.get(k)) for k in header})

    if isinstance(target, str):
        with open(target, "w", encoding="utf-8", newline="") as fh:
            _write(fh)
    else:
        _write(target)


def write_json(rows: Sequence[Dict[str, Any]], target: Union[str, IO[str]]) -> None:
    text = json.dumps(list(rows), ensure_ascii=False, indent=2) + "\n"
    if isinstance(target, str):
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        target.write(text)


def write_jsonl(rows: Sequence[Dict[str, Any]], target: Union[str, IO[str]]) -> None:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    if isinstance(target, str):
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        target.write(text)
