"""Checks that the examples, recipes and README stay in step with the client."""
from __future__ import annotations

import contextlib
import glob
import io
import json
import os
import re
import shlex
import unittest
from unittest import mock

from helpers import ROOT

from app_store_scraper_api.cli import main
from app_store_scraper_api.client import INPUT_FIELDS, has_source, validate_input

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


def recipe_cli_args(text):
    """The arguments of the `python -m app_store_scraper_api` call in a workflow's run block."""
    match = re.search(r"python -m app_store_scraper_api((?:[^\n]*\\\n)*[^\n]*)", text)
    return shlex.split(match.group(1).replace("\\\n", " ").replace("$day", "2026-12-04"))


class ExampleFilesTest(unittest.TestCase):
    def test_example_rows_are_real_search_rows(self):
        rows = json.loads(read("examples", "budget_search_output.json"))
        self.assertTrue(rows)
        for row in rows:
            self.assertEqual(len(row), 44)
            for field in ("track_id", "app_name", "developer", "category", "price",
                          "avg_rating", "rating_count", "app_url", "chart_rank", "search_term",
                          "search_rank", "search_matches", "source", "country", "scraped_at"):
                self.assertIn(field, row)
            self.assertEqual((row["search_term"], row["source"], row["country"]),
                             ("budget", "search", "us"))
        ranks = [r["search_rank"] for r in rows]
        self.assertEqual(ranks, sorted(ranks))
        self.assertIsNone(EMAIL.search(json.dumps(rows, ensure_ascii=False)))

    def test_example_inputs_are_valid(self):
        paths = sorted(glob.glob(os.path.join(ROOT, "examples", "input_*.json")))
        self.assertEqual(len(paths), 3)
        for path in paths:
            with self.subTest(path=os.path.basename(path)):
                with open(path, encoding="utf-8") as fh:
                    run_input = json.load(fh)
                self.assertEqual(validate_input(run_input), [])
                self.assertTrue(has_source(run_input))

    def test_quickstart_file_matches_the_readme(self):
        script = read("examples", "quickstart_apify_client.py")
        readme = read("README.md")
        block = re.search(r"## Quick start \(Python\).*?```python\n(.*?)```", readme, re.S)
        self.assertIsNotNone(block)
        for line in block.group(1).splitlines():
            code = line.split("  #")[0].rstrip()
            if code:
                self.assertIn(code, script)


class ReadmeTest(unittest.TestCase):
    def test_every_input_field_is_documented(self):
        readme = read("README.md")
        for field in INPUT_FIELDS:
            self.assertIn(f"| `{field}` |", readme)

    def test_links_to_the_actor(self):
        self.assertIn("https://apify.com/flash_scraper/app-store-scraper", read("README.md"))

    def test_github_meta(self):
        meta = json.loads(read("GITHUB_META.json"))
        self.assertLessEqual(len(meta["description"]), 160)
        self.assertTrue(5 <= len(meta["topics"]) <= 8)


class RecipesTest(unittest.TestCase):
    def test_recipes_are_scheduled_and_keep_state_in_the_cache(self):
        paths = sorted(glob.glob(os.path.join(ROOT, "recipes", "*.yml")))
        self.assertEqual(len(paths), 2)
        for path in paths:
            with self.subTest(recipe=os.path.basename(path)):
                text = read("recipes", os.path.basename(path))
                for needle in ("schedule:", "cron:", "${{ secrets.APIFY_TOKEN }}",
                               "actions/cache/restore@", "actions/cache/save@",
                               "actions/upload-artifact@", "steps.scrape.outputs.rows"):
                    self.assertIn(needle, text)
                args = recipe_cli_args(text)
                state = args[args.index("--only-new") + 1]
                self.assertTrue(state.startswith(".app-store-state/"))
                self.assertEqual(text.count("path: .app-store-state"), 2)
                self.assertTrue(args[args.index("--out") + 1].endswith(".csv"))

    def test_recipe_command_lines_are_valid(self):
        for path in sorted(glob.glob(os.path.join(ROOT, "recipes", "*.yml"))):
            with self.subTest(recipe=os.path.basename(path)):
                args = recipe_cli_args(read("recipes", os.path.basename(path)))
                out = io.StringIO()
                with mock.patch.dict(os.environ, {}, clear=True), \
                        contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(io.StringIO()):
                    code = main(args + ["--dry-run"])
                self.assertEqual(code, 0)
                run_input = json.loads(out.getvalue())["input"]
                self.assertTrue(has_source(run_input))


if __name__ == "__main__":
    unittest.main()
