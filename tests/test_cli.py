"""CLI tests against a local fake of the Apify API (no network, no token, no charge)."""
from __future__ import annotations

import contextlib
import csv
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from fake_apify import TOKEN, FakeApify
from helpers import app_row, review

from app_store_scraper_api.cli import main


def run_cli(args, env=None):
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, env or {}, clear=True), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(args)
        except SystemExit as exc:   # argparse errors
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def path(self, name):
        return os.path.join(self.tmp.name, name)

    def env(self, fake, **extra):
        return {"APIFY_TOKEN": TOKEN, "APIFY_API_BASE_URL": fake.base_url, **extra}

    def test_dry_run_needs_no_token_and_sends_nothing(self):
        code, out, _err = run_cli(["--chart", "top_grossing", "--genre", "finance",
                                   "--country", "gb", "-n", "50", "--max-charge-usd", "0.2",
                                   "--dry-run"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {
            "actor": "flash_scraper~app-store-scraper",
            "input": {"chart": "top_grossing", "genre": "finance", "country": "gb",
                      "maxItems": 50},
            "maxTotalChargeUsd": 0.2})

    def test_only_apps_asks_for_every_app_named(self):
        code, out, _err = run_cli(["--app", "389801252", "--app", "com.picsart.studio",
                                   "--rows", "reviews", "--dry-run"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["input"], {
            "appIds": ["389801252", "com.picsart.studio"], "includeReviews": True,
            "maxItems": 2})

    def test_nothing_to_scrape_is_a_usage_error(self):
        code, _out, err = run_cli(["--country", "us", "--dry-run"])
        self.assertEqual(code, 2)
        self.assertIn("say what to scrape", err)

    def test_out_of_range_numbers_are_usage_errors(self):
        for args in (["-s", "x", "-n", "0"], ["-s", "x", "-n", "501"],
                     ["-s", "x", "--reviews-per-app", "60"], ["-s", "x", "--max-charge-usd", "0"]):
            with self.subTest(args=args):
                code, _out, _err = run_cli(args + ["--dry-run"])
                self.assertEqual(code, 2)

    def test_missing_token_exits_2(self):
        code, _out, err = run_cli(["--search", "budget"])
        self.assertEqual(code, 2)
        self.assertIn("APIFY_TOKEN", err)

    def test_search_to_csv_with_github_outputs(self):
        gh_output, gh_summary = self.path("gh_output"), self.path("gh_summary")
        out_file = self.path("out/apps.csv")
        with FakeApify([app_row(1, "One"), app_row(2, "Two")]) as fake:
            code, stdout, err = run_cli(
                ["--search", "budget", "--search", "expense tracker", "-n", "5",
                 "--max-charge-usd", "0.5", "--out", out_file],
                self.env(fake, GITHUB_OUTPUT=gh_output, GITHUB_STEP_SUMMARY=gh_summary))
        self.assertEqual(code, 0, err)
        self.assertEqual(stdout, "")
        start = fake.calls("POST", "/v2/actors/")[0]
        self.assertEqual(start["body"], {"searchTerms": ["budget", "expense tracker"],
                                         "maxItems": 5})
        self.assertEqual(start["query"], {"maxTotalChargeUsd": "0.5"})
        with open(out_file, encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual([r["app_name"] for r in rows], ["One", "Two"])
        self.assertIn("Run run1 SUCCEEDED, 2 app row(s)", err)
        self.assertIn("Actor status: Done.", err)
        self.assertIn("Run in Apify Console: https://console.apify.com/view/runs/run1", err)
        with open(gh_output, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "rows=2\n")
        with open(gh_summary, encoding="utf-8") as fh:
            self.assertIn("2 app row(s)", fh.read())

    def test_json_goes_to_stdout_by_default(self):
        with FakeApify([app_row(1, "One")]) as fake:
            code, stdout, _err = run_cli(["-s", "budget"], self.env(fake))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout)[0]["app_name"], "One")

    def test_jsonl_from_the_file_extension(self):
        out_file = self.path("apps.jsonl")
        with FakeApify([app_row(1), app_row(2)]) as fake:
            code, _stdout, _err = run_cli(["-s", "budget", "-o", out_file], self.env(fake))
        self.assertEqual(code, 0)
        with open(out_file, encoding="utf-8") as fh:
            self.assertEqual([json.loads(line)["track_id"] for line in fh], [1, 2])

    def test_only_new_reviews_across_two_runs(self):
        items = [app_row(1, "One", reviews=[review("r1"), review("r2")]),
                 app_row(2, "Two", reviews=[review("r3")])]
        state = self.path("state/seen.json")
        first_csv, second_csv = self.path("first.csv"), self.path("second.csv")
        gh_output = self.path("gh_output")
        with FakeApify(items) as fake:
            args = ["--app", "389801252", "--app", "com.picsart.studio", "--rows", "reviews",
                    "--reviews-per-app", "50", "--only-new", state]
            code1, _o, err1 = run_cli(args + ["--out", first_csv], self.env(fake))
            code2, _o, err2 = run_cli(args + ["--out", second_csv],
                                      self.env(fake, GITHUB_OUTPUT=gh_output))
        self.assertEqual((code1, code2), (0, 0))
        self.assertEqual(fake.calls("POST", "/v2/actors/")[0]["body"], {
            "appIds": ["389801252", "com.picsart.studio"], "includeReviews": True,
            "reviewsPerApp": 50, "maxItems": 2})
        self.assertIn("2 app row(s), 3 review(s), 3 new", err1)
        self.assertIn("2 app row(s), 3 review(s), 0 new", err2)
        with open(first_csv, encoding="utf-8", newline="") as fh:
            first = list(csv.DictReader(fh))
        self.assertEqual([r["review_id"] for r in first], ["r1", "r2", "r3"])
        with open(second_csv, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        self.assertEqual(len(lines), 1)   # the header only
        self.assertEqual(lines[0].split(",")[:6],
                         ["country", "track_id", "app_name", "developer", "app_url", "review_id"])
        with open(gh_output, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "rows=0\n")

    def test_failed_run_without_rows_exits_3_and_writes_nothing(self):
        state = self.path("seen.json")
        out_file = self.path("apps.csv")
        with FakeApify([], final_status="TIMED-OUT", status_message="Timed out") as fake:
            code, _stdout, err = run_cli(["-s", "budget", "--only-new", state,
                                          "--out", out_file], self.env(fake))
        self.assertEqual(code, 3)
        self.assertIn("TIMED-OUT", err)
        self.assertFalse(os.path.exists(state))
        self.assertFalse(os.path.exists(out_file))

    def test_failed_run_still_writes_the_rows_it_delivered(self):
        out_file = self.path("apps.json")
        with FakeApify([app_row(1, "One")], final_status="ABORTED",
                       status_message="Aborted by the user") as fake:
            code, _stdout, err = run_cli(["-s", "budget", "--out", out_file], self.env(fake))
        self.assertEqual(code, 3)
        self.assertIn("ABORTED", err)
        with open(out_file, encoding="utf-8") as fh:
            self.assertEqual([r["app_name"] for r in json.load(fh)], ["One"])

    def test_api_error_exits_1(self):
        with FakeApify([], start_error=(402, "not-enough-usage-to-run-paid-actor",
                                        "Not enough usage left")) as fake:
            code, _stdout, err = run_cli(["-s", "budget"], self.env(fake))
        self.assertEqual(code, 1)
        self.assertIn("HTTP 402", err)

    def test_input_file_with_flags_on_top(self):
        input_file = self.path("input.json")
        with open(input_file, "w", encoding="utf-8") as fh:
            json.dump({"searchTerms": ["photo editor"], "country": "de", "maxItems": 10,
                       "searchterm": "typo"}, fh)
        code, out, err = run_cli(["--input", input_file, "--country", "fr", "--genre", "games",
                                  "--dry-run"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["input"], {"searchTerms": ["photo editor"],
                                                    "country": "fr", "maxItems": 10,
                                                    "searchterm": "typo", "genre": "games"})
        self.assertIn("--genre only applies together with --chart", err)
        self.assertIn("no field 'searchterm'", err)

    def test_input_file_with_a_bad_value_is_refused_before_running(self):
        input_file = self.path("input.json")
        with open(input_file, "w", encoding="utf-8") as fh:
            json.dump({"chart": "top_new"}, fh)
        code, _out, err = run_cli(["--input", input_file])
        self.assertEqual(code, 2)
        self.assertIn("chart must be one of", err)


if __name__ == "__main__":
    unittest.main()
