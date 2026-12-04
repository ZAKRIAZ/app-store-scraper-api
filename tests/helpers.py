"""Shared test helpers: rows shaped like the actor's output, and a client wired to the fake API."""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from fake_apify import TOKEN  # noqa: E402

from app_store_scraper_api import AppStoreScraper  # noqa: E402


def app_row(track_id, name="Test App", country="us", reviews=None, **extra):
    row = {"track_id": track_id, "app_name": name, "developer": "Test Studio",
           "app_url": f"https://apps.apple.com/us/app/test/id{track_id}",
           "categories": ["Finance", "Productivity"], "chart_rank": None,
           "search_term": "budget", "search_rank": 1,
           "search_matches": [{"term": "budget", "rank": 1}], "source": "search",
           "country": country, "scraped_at": "2026-12-04T12:00:03Z"}
    if reviews is not None:
        row["reviews"] = reviews
        row["review_count_fetched"] = len(reviews)
    row.update(extra)
    return row


def review(review_id, rating=5, title="Great", body="Works well."):
    return {"rating": rating, "title": title, "body": body, "author": "reviewer",
            "version": "1.2.3", "updated": "2026-12-03T10:00:00-07:00",
            "review_id": review_id, "vote_sum": 0, "vote_count": 0}


def scraper_for(fake, **kwargs):
    return AppStoreScraper(TOKEN, base_url=fake.base_url, sleep=lambda _s: None, **kwargs)
