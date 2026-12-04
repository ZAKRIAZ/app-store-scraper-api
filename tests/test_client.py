"""Client tests against a local fake of the Apify API (no network, no token, no charge)."""
from __future__ import annotations

import csv
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from fake_apify import TOKEN, FakeApify
from helpers import app_row, review, scraper_for

from app_store_scraper_api import (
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
    write_jsonl,
)


class BuildInputTest(unittest.TestCase):
    def test_unset_arguments_are_left_out(self):
        self.assertEqual(build_input(), {})
        self.assertEqual(build_input(search_terms="budget"), {"searchTerms": ["budget"]})
        self.assertEqual(build_input(chart="none"), {})

    def test_full_input(self):
        self.assertEqual(
            build_input(search_terms=["budget", " expense tracker "],
                        app_ids=[389801252, "com.picsart.studio"], chart="top_grossing",
                        genre="finance", country="gb", entity="iPadSoftware", max_items=50,
                        include_reviews=True, reviews_per_app=50, full_description=False),
            {"searchTerms": ["budget", "expense tracker"],
             "appIds": ["389801252", "com.picsart.studio"], "chart": "top_grossing",
             "genre": "finance", "country": "gb", "entity": "iPadSoftware", "maxItems": 50,
             "includeReviews": True, "reviewsPerApp": 50, "fullDescription": False})

    def test_values_outside_the_input_schema_are_refused(self):
        for kwargs in ({"chart": "top_new"}, {"genre": "puzzle"}, {"entity": "macSoftware"},
                       {"max_items": 0}, {"max_items": 501}, {"max_items": True},
                       {"max_items": "50"}, {"reviews_per_app": 51}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                build_input(**kwargs)


class ValidateInputTest(unittest.TestCase):
    def test_valid_inputs_pass_and_unknown_fields_are_listed(self):
        self.assertEqual(validate_input({"searchTerms": ["budget"], "maxItems": 5}), [])
        self.assertEqual(validate_input({"appIds": ["389801252", 324684580],
                                         "includeReviews": True, "reviewsPerApp": 50}), [])
        self.assertEqual(validate_input({"chart": "none", "searchTerm": "typo"}), ["searchTerm"])

    def test_values_the_schema_refuses(self):
        for bad in ({"searchTerms": "budget"}, {"searchTerms": [1]}, {"appIds": [True]},
                    {"chart": "top_new"}, {"genre": "puzzle"}, {"entity": "mac"},
                    {"country": 1}, {"maxItems": 0}, {"maxItems": 501}, {"maxItems": "5"},
                    {"reviewsPerApp": 51}, {"includeReviews": "yes"},
                    {"fullDescription": 1}, ["not", "an", "object"]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_input(bad)

    def test_has_source(self):
        self.assertFalse(has_source({}))
        self.assertFalse(has_source({"chart": "none", "country": "us"}))
        self.assertTrue(has_source({"searchTerms": ["budget"]}))
        self.assertTrue(has_source({"appIds": ["389801252"]}))
        self.assertTrue(has_source({"chart": "top_free"}))


class RunTest(unittest.TestCase):
    def test_starts_waits_and_reads_every_page(self):
        items = [app_row(1000 + i) for i in range(2500)]
        with FakeApify(items, polls_before_finish=3) as fake:
            scraper = scraper_for(fake)
            rows = scraper.run({"searchTerms": ["budget"], "maxItems": 5},
                               max_total_charge_usd=0.5, timeout_secs=300)
        self.assertEqual(len(rows), 2500)
        self.assertEqual(rows[-1]["track_id"], 3499)
        start = fake.calls("POST", "/v2/actors/")
        self.assertEqual(len(start), 1)
        self.assertEqual(start[0]["path"], "/v2/actors/flash_scraper~app-store-scraper/runs")
        self.assertEqual(start[0]["body"], {"searchTerms": ["budget"], "maxItems": 5})
        self.assertEqual(start[0]["query"], {"maxTotalChargeUsd": "0.5", "timeout": "300"})
        self.assertEqual(start[0]["headers"]["Content-Type"], "application/json")
        polls = fake.calls("GET", "/v2/actor-runs/")
        self.assertEqual(len(polls), 3)
        self.assertTrue(all(p["query"] == {"waitForFinish": "60"} for p in polls))
        pages = fake.calls("GET", "/v2/datasets/")
        self.assertEqual([p["query"]["offset"] for p in pages], ["0", "1000", "2000"])
        self.assertEqual(scraper.last_run["status"], "SUCCEEDED")

    def test_token_travels_in_the_header_only(self):
        with FakeApify([app_row(1)]) as fake:
            scraper = scraper_for(fake)
            scraper.run({"searchTerms": ["budget"]})
        self.assertTrue(fake.requests)
        for request in fake.requests:
            self.assertEqual(request["headers"]["Authorization"], f"Bearer {TOKEN}")
            self.assertNotIn(TOKEN, request["raw_url"])
        self.assertNotIn(TOKEN, repr(scraper))

    def test_actor_id_with_a_slash_is_accepted(self):
        with FakeApify([]) as fake:
            scraper_for(fake, actor_id="someone/some-actor").run({"chart": "top_free"})
        self.assertEqual(fake.calls("POST", "/v2/actors/")[0]["path"],
                         "/v2/actors/someone~some-actor/runs")

    def test_failed_run_raises_with_the_status_message_and_delivered_rows(self):
        with FakeApify([app_row(1)], final_status="FAILED",
                       status_message="Apple was down") as fake:
            with self.assertRaises(RunFailedError) as caught:
                scraper_for(fake).run({"searchTerms": ["budget"]})
        self.assertIn("FAILED: Apple was down", str(caught.exception))
        self.assertEqual(caught.exception.run["defaultDatasetId"], "dataset1")
        self.assertEqual([r["track_id"] for r in caught.exception.items], [1])

    def test_failed_run_with_no_rows(self):
        with FakeApify([], final_status="TIMED-OUT", status_message="Timed out") as fake:
            with self.assertRaises(RunFailedError) as caught:
                scraper_for(fake).run({"searchTerms": ["budget"]})
        self.assertEqual(caught.exception.items, [])
        self.assertEqual(caught.exception.error_type, "TIMED-OUT")

    def test_bad_token_gives_a_clear_error_without_the_token(self):
        with FakeApify([]) as fake:
            scraper = AppStoreScraper("wrong-token", base_url=fake.base_url,
                                      sleep=lambda _s: None)
            with self.assertRaises(ApifyError) as caught:
                scraper.run({"searchTerms": ["budget"]})
        self.assertEqual(caught.exception.status, 401)
        self.assertEqual(caught.exception.error_type, "user-or-token-not-found")
        self.assertNotIn("wrong-token", str(caught.exception))

    def test_invalid_input_error_is_passed_on(self):
        error = (400, "invalid-input", "Input is not valid: Field input.maxItems must be <= 500")
        with FakeApify([], start_error=error) as fake:
            with self.assertRaises(ApifyError) as caught:
                scraper_for(fake).run({"maxItems": 900})
        self.assertIn("invalid-input", str(caught.exception))
        self.assertIn("maxItems", str(caught.exception))

    def test_start_is_never_retried(self):
        # A lost reply to the start request may still have started (and billed) a run.
        with FakeApify([], start_error=(502, "bad-gateway", "Bad gateway")) as fake:
            with self.assertRaises(ApifyError):
                scraper_for(fake).run({"searchTerms": ["budget"]})
        self.assertEqual(len(fake.calls("POST", "/v2/actors/")), 1)

    def test_reads_are_retried_on_server_errors(self):
        slept = []
        with FakeApify([app_row(1), app_row(2)], dataset_failures=2) as fake:
            scraper = AppStoreScraper(TOKEN, base_url=fake.base_url, sleep=slept.append)
            rows = scraper.run({"searchTerms": ["budget"]})
        self.assertEqual(len(rows), 2)
        self.assertEqual(slept, [2, 4])

    def test_waiting_can_be_capped(self):
        with FakeApify([], never_finish=True) as fake:
            with self.assertRaises(ApifyError) as caught:
                scraper_for(fake).run({"searchTerms": ["budget"]}, max_wait_secs=0)
        self.assertIn("still RUNNING", str(caught.exception))

    def test_unreachable_api(self):
        scraper = AppStoreScraper(TOKEN, base_url="http://127.0.0.1:9/v2", retries=2,
                                  request_timeout=2, sleep=lambda _s: None)
        with self.assertRaises(ApifyError) as caught:
            scraper.wait("run1")
        self.assertIn("Could not reach the Apify API", str(caught.exception))

    def test_missing_token_is_reported_before_any_request(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ApifyError) as caught:
                AppStoreScraper()
        self.assertIn("APIFY_TOKEN", str(caught.exception))

    def test_token_and_base_url_from_the_environment(self):
        with FakeApify([app_row(7)]) as fake:
            env = {"APIFY_TOKEN": TOKEN, "APIFY_API_BASE_URL": fake.base_url}
            with mock.patch.dict(os.environ, env, clear=True):
                rows = AppStoreScraper(sleep=lambda _s: None).search("budget", max_items=5)
        self.assertEqual(rows[0]["track_id"], 7)
        self.assertEqual(fake.calls("POST", "/v2/actors/")[0]["body"],
                         {"searchTerms": ["budget"], "maxItems": 5})


class ShortcutTest(unittest.TestCase):
    def test_shortcuts_send_the_matching_input(self):
        with FakeApify([]) as fake:
            scraper = scraper_for(fake)
            scraper.search(["budget"], country="gb", ipad=True)
            scraper.top_chart("top_grossing", genre="finance", max_items=50)
            scraper.apps(["389801252", "com.picsart.studio", "324684580"])
            scraper.reviews("389801252", country="de")
        bodies = [r["body"] for r in fake.calls("POST", "/v2/actors/")]
        self.assertEqual(bodies, [
            {"searchTerms": ["budget"], "country": "gb", "entity": "iPadSoftware"},
            {"chart": "top_grossing", "genre": "finance", "maxItems": 50},
            {"appIds": ["389801252", "com.picsart.studio", "324684580"], "maxItems": 3},
            {"appIds": ["389801252"], "country": "de", "maxItems": 1, "includeReviews": True,
             "reviewsPerApp": 50},
        ])

    def test_reviews_returns_one_row_per_review(self):
        items = [app_row(1, "One", reviews=[review("r1"), review("r2", rating=2)]),
                 app_row(2, "Two", reviews=[])]
        with FakeApify(items) as fake:
            rows = scraper_for(fake).reviews(["1", "2"])
        self.assertEqual([r["review_id"] for r in rows], ["r1", "r2"])
        self.assertEqual(rows[1]["review_rating"], 2)
        self.assertEqual(rows[1]["app_name"], "One")


class RowsTest(unittest.TestCase):
    def test_review_rows_skip_apps_without_reviews(self):
        apps = [app_row(1, reviews=None), app_row(2, reviews=[]),
                {**app_row(3), "reviews": None},
                app_row(4, "Four", reviews=[review("r9", title="Crash")])]
        rows = review_rows(apps)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0], {
            "country": "us", "track_id": 4, "app_name": "Four", "developer": "Test Studio",
            "app_url": "https://apps.apple.com/us/app/test/id4", "review_id": "r9",
            "review_rating": 5, "review_title": "Crash", "review_body": "Works well.",
            "review_author": "reviewer", "review_app_version": "1.2.3",
            "review_updated": "2026-12-03T10:00:00-07:00", "review_vote_sum": 0,
            "review_vote_count": 0, "scraped_at": "2026-12-04T12:00:03Z"})

    def test_row_key(self):
        self.assertEqual(row_key(app_row(42, country="gb")), "gb:app:42")
        review_row = review_rows([app_row(42, reviews=[review("r1")])])[0]
        self.assertEqual(row_key(review_row), "us:review:r1")
        no_id = {**review_row, "review_id": None}
        self.assertTrue(row_key(no_id).startswith("us:review:42|"))

    def test_seen_store_keeps_only_new_rows_across_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = os.path.join(tmp, "state", "seen.json")
            first = filter_new([app_row(1), app_row(2), app_row(2)], state)
            self.assertEqual([r["track_id"] for r in first], [1, 2])
            second = filter_new([app_row(2), app_row(3), app_row(1, country="gb")], state)
            self.assertEqual([(r["track_id"], r["country"]) for r in second],
                             [(3, "us"), (1, "gb")])
            with open(state, encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertEqual(saved["seen"], ["us:app:1", "us:app:2", "us:app:3", "gb:app:1"])
            self.assertEqual(filter_new([app_row(3)], state), [])

    def test_seen_store_keeps_the_newest_keys_when_full(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "seen.json")
            store = SeenStore(path, max_keys=2)
            store.select_new([app_row(1), app_row(2), app_row(3)])
            store.save()
            self.assertEqual(SeenStore(path).keys, ["us:app:2", "us:app:3"])

    def test_seen_store_refuses_a_foreign_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "seen.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(["not", "a", "state"], fh)
            with self.assertRaises(ValueError):
                SeenStore(path)

    def test_csv_flattens_lists_and_neutralises_formulas(self):
        rows = [app_row(1, "=HYPERLINK(\"x\")", is_free=True, price=0.0),
                app_row(2, "Plain", developer=None)]
        buf = io.StringIO()
        write_csv(rows, buf)
        parsed = list(csv.DictReader(io.StringIO(buf.getvalue())))
        self.assertEqual(list(parsed[0])[:6], ["chart_rank", "search_rank", "search_term",
                                               "track_id", "app_name", "developer"])
        self.assertEqual(parsed[0]["app_name"], "'=HYPERLINK(\"x\")")
        self.assertEqual(parsed[0]["categories"], "Finance; Productivity")
        self.assertEqual(json.loads(parsed[0]["search_matches"]), [{"term": "budget", "rank": 1}])
        self.assertEqual(parsed[0]["is_free"], "true")
        self.assertEqual(parsed[0]["chart_rank"], "")
        self.assertEqual(parsed[1]["developer"], "")

    def test_csv_of_review_rows_and_of_no_rows(self):
        rows = review_rows([app_row(1, reviews=[review("r1", body="+1 for dark mode")])])
        buf = io.StringIO()
        write_csv(rows, buf)
        parsed = list(csv.DictReader(io.StringIO(buf.getvalue())))
        self.assertEqual(list(parsed[0])[:6], ["country", "track_id", "app_name", "developer",
                                               "app_url", "review_id"])
        self.assertEqual(parsed[0]["review_body"], "'+1 for dark mode")
        empty = io.StringIO()
        write_csv([], empty, columns=["review_id", "review_rating"])
        self.assertEqual(empty.getvalue().strip(), "review_id,review_rating")

    def test_jsonl(self):
        buf = io.StringIO()
        write_jsonl([app_row(1), app_row(2)], buf)
        self.assertEqual([json.loads(line)["track_id"] for line in buf.getvalue().splitlines()],
                         [1, 2])


if __name__ == "__main__":
    unittest.main()
