# Examples

| File | What it is |
|---|---|
| [quickstart_apify_client.py](quickstart_apify_client.py) | The README quick start: the official `apify-client` package, 8 lines of code |
| [input_keyword_search.json](input_keyword_search.json) | Keyword search input: `budget`, 5 apps (the input of our test run) |
| [input_top_chart.json](input_top_chart.json) | Top chart input: Top Grossing, Finance, US, 50 apps |
| [input_app_reviews.json](input_app_reviews.json) | Three named apps (id, App Store URL, bundle id) with their 50 most recent reviews |
| [budget_search_output.json](budget_search_output.json) | Real output rows |

Use an input file with the CLI: `python -m app_store_scraper_api --input examples/input_top_chart.json --out chart.csv`.

`budget_search_output.json` holds rows from our test run of the actor's current code on 2026-12-04 with `input_keyword_search.json`. The run returned 5 apps; the file has 4 of them, because the third app is published under a private person's name, so that row is left out. One email address in an app's release notes is replaced with `[email removed]`. Every other value is exactly as the run returned it. Apple's results change over time, so the same input returns different rows on another day.
