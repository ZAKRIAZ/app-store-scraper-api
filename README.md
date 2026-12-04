# App Store Scraper API

**Apple App Store data as JSON or CSV from one API call: keyword search results with their rank, top charts (Top Free, Top Paid and Top Grossing, by category and country) and recent customer reviews.** An App Store scraper API for ASO keyword research, top chart tracking, competitor monitoring and review mining. Every app comes back as one flat row: name, developer, price, average rating, rating count, version, release dates, App Store URL, bundle id, category, languages, file size, plus the keyword rank or chart rank that found it, and optionally its most recent reviews.

**How it works, plainly:** this repository is a small Python client and command line for the [Apple App Store Scraper](https://apify.com/flash_scraper/app-store-scraper) actor on Apify. It is published by Flash Scrape, the developer of that actor. Nothing is scraped on your machine: the client starts the actor on **your own Apify account** with **your own Apify API token** (the `APIFY_TOKEN` environment variable), waits for the run and downloads the rows. **Apify bills the run to your Apify account**: $3.00 per 1,000 app rows on the Apify Free plan, down to $2.10 per 1,000 on the Business plan ([pricing](https://apify.com/flash_scraper/app-store-scraper/pricing)). The actor reads Apple's public iTunes Search and Lookup API, the App Store top-chart RSS feeds and the public customer-review RSS feed, so you need no Apple developer account and no Apple API key.

## Quick start (Python)

1. Create an Apify account, then an API token in [Console > Settings > API & Integrations](https://console.apify.com/settings/integrations).
2. `export APIFY_TOKEN=<your token>`
3. `pip install apify-client` (version 3 or later, which needs Python 3.11+)

```python
import os
from apify_client import ApifyClient  # pip install apify-client

client = ApifyClient(os.environ["APIFY_TOKEN"])
run = client.actor("flash_scraper/app-store-scraper").call(
    run_input={"searchTerms": ["budget"], "country": "us", "maxItems": 5})
for app in client.dataset(run.default_dataset_id).iterate_items():
    print(app["search_rank"], app["app_name"], app["avg_rating"], app["rating_count"])
```

For the rows our test run of this search returned on 2026-12-04, the `print` line outputs (Apple's results change over time, so yours will differ):

```text
1 Budget app - spending tracker 4.72 16475
2 EveryDollar: Budget Management 4.73 84287
3 Fleur - Budget Planner App 4.8 13347
4 Monarch: Budget & Track Money 4.89 121208
5 Rocket Money - Bills & Budgets 4.47 412691
```

While it waits, `apify-client` also prints the run's log and status to the terminal. This search returns 5 app rows: $0.015 at the Apify Free plan price. The same script is in [examples/quickstart_apify_client.py](examples/quickstart_apify_client.py).

## curl (one HTTP call)

```bash
curl -X POST "https://api.apify.com/v2/actors/flash_scraper~app-store-scraper/run-sync-get-dataset-items" \
  -H "Authorization: Bearer $APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"chart": "top_grossing", "genre": "finance", "country": "us", "maxItems": 10}'
```

The answer is a JSON array of app rows; add `?format=csv` to the URL for CSV. This endpoint waits at most 300 seconds for the run and answers `408` if it is not done by then ([Apify API docs](https://docs.apify.com/api/v2/actor-run-sync-get-dataset-items-post)), so use it for small requests and the Python client for big ones.

## Command line (this repo, no dependencies)

The client in this repo uses only the Python standard library (Python 3.9 or newer). Clone or download the repository, then run from its folder (use `python3` if your system has no `python` command):

```bash
export APIFY_TOKEN=<your token>

# keyword search: which apps rank for "budget" in the US store, with their position
python -m app_store_scraper_api --search budget --max-items 20 --out budget-apps.csv

# top chart: the 50 top-grossing Finance apps in the UK store
python -m app_store_scraper_api --chart top_grossing --genre finance --country gb --max-items 50 --out finance-gb.csv

# reviews: the 50 most recent US reviews of two apps, one CSV row per review
python -m app_store_scraper_api --app 389801252 --app com.spotify.client --rows reviews --reviews-per-app 50 --out reviews.csv

# only the reviews that earlier runs with the same state file did not return
python -m app_store_scraper_api --app 389801252 --rows reviews --reviews-per-app 50 --only-new seen.json --out new-reviews.csv

# see the exact actor input without calling Apify (no token needed, no cost)
python -m app_store_scraper_api --chart top_free --genre games --dry-run

python -m app_store_scraper_api --help
```

Rows go to stdout (or `--out FILE`) as `json`, `jsonl` or `csv`; the run id, status, the actor's status message and the Apify Console link go to stderr. `pip install .` in the repository folder also installs an `app-store-scraper` command that does the same. Exit codes: `0` the run succeeded (also when it returned zero rows: the status message says why), `1` Apify API error, `2` bad arguments or no token, `3` the run ended `FAILED`, `ABORTED` or `TIMED-OUT` (rows it delivered before that are still written).

As a library:

```python
from app_store_scraper_api import AppStoreScraper

scraper = AppStoreScraper()  # reads APIFY_TOKEN
chart = scraper.top_chart("top_grossing", genre="finance", country="us", max_items=50)
apps = scraper.search(["budget", "expense tracker"], country="us", max_items=40)
reviews = scraper.reviews(["389801252", "com.spotify.client"], country="us")  # one dict per review
print(scraper.last_run["statusMessage"])
```

Each call starts one actor run. `max_total_charge_usd=` asks Apify to cap what that run may charge.

## App Store top charts API

Set `chart` to `top_free`, `top_paid` or `top_grossing` and `genre` to one of 26 categories (`all`, `finance`, `games`, `health_fitness`, `productivity`, `business`, `education`, `shopping`, `social_networking`, `photo_video`, ...). Each row carries `chart_rank` (1 = top), `chart_name` and `chart_genre`, plus the app's price, rating, rating count and publisher, which the chart feed itself does not include. Apple lists at most 100 apps per chart, and charts are per storefront (`country`). Top Grossing ranks apps by revenue; Apple does not publish the amounts.

```json
{ "chart": "top_grossing", "genre": "finance", "country": "us", "maxItems": 50 }
```

## Apple App Store reviews scraper

Name the apps in `appIds` (App Store id such as `389801252`, App Store URL, or bundle id such as `com.spotify.client`) and turn on `includeReviews`. Each app row gets a `reviews` array with up to `reviewsPerApp` (1-50) of its most recent reviews in that storefront: `rating`, `title`, `body`, `author`, `version` (the app version reviewed), `updated`, `review_id`, `vote_sum`, `vote_count`. The CLI's `--rows reviews` (or `AppStoreScraper.reviews()`) turns them into one row per review. Billing is per app row, so 3 apps with 50 reviews each are 3 rows.

```json
{ "appIds": ["389801252", "https://apps.apple.com/us/app/spotify-music-and-podcasts/id324684580", "com.picsart.studio"], "includeReviews": true, "reviewsPerApp": 50, "country": "us", "maxItems": 3 }
```

## Daily new reviews or new chart entries (GitHub Actions)

[recipes/](recipes/) holds two workflows that run once a day on a schedule with your token as the `secrets.APIFY_TOKEN` repository secret and save **only the rows that are new since the last run** as a CSV artifact: new reviews of the apps you list, or apps that entered a top chart. The actor has no only-new input of its own, so the workflows keep the list of rows already seen in the GitHub Actions cache and filter after the run; Apify still bills every row the run returns. Setup, cost and limits: [recipes/README.md](recipes/README.md).

## Inputs

The actor's input fields (full schema on the [input page](https://apify.com/flash_scraper/app-store-scraper/input-schema)). Send at least one of `searchTerms`, `appIds` or `chart`; combine them freely. A call with none of them makes the actor search `photo editor` as a sample, so the CLI refuses it.

| Field | CLI option | What it does |
|---|---|---|
| `searchTerms` | `--search` | Keywords; each is searched separately and the results are merged and deduplicated by app. Apple's search lists up to about 200 apps per term. |
| `appIds` | `--app` | Specific apps: App Store ids (`389801252`), App Store URLs or bundle ids (`com.burbn.instagram`). They come first in the results, in your order. An app Apple does not find in the storefront returns no row and costs nothing. |
| `chart` | `--chart` | `top_free`, `top_paid` or `top_grossing` (default `none`). Adds `chart_rank` to each row. |
| `genre` | `--genre` | The chart's category, one of 26 (default `all`). Only used with a chart. |
| `country` | `--country` | Two-letter storefront code such as `us`, `gb`, `de` (default `us`). `uk` and `usa` are read as `gb` and `us`. A code Apple does not serve returns no apps and is not charged. |
| `entity` | `--ipad` | `software` (iPhone and universal apps, the default) or `iPadSoftware` (iPad apps), for the keyword search. |
| `maxItems` | `--max-items` | Maximum app rows across all sources, 1-500 (default 100). Named apps come first; chart and search results then share the rest in turns. |
| `includeReviews` | `--reviews`, `--rows reviews` | Attach a `reviews` array to every app row (default off). |
| `reviewsPerApp` | `--reviews-per-app` | Recent reviews per app, 1-50 (default 20). |
| `fullDescription` | `--full-description` | Full description and release notes instead of the first ~500 characters (default off). |

`--input FILE` sends a JSON file as the actor input (the flags override its keys), and the client checks it against these fields before anything runs. Run options: `--max-charge-usd` (maximum charge for the run), `--timeout` (run timeout in seconds; the actor's default is 3600), `--format`, `--out`, `--only-new`, `--dry-run`.

## Example output

A real row from our test run of the actor's current code on 2026-12-04 with the input in [examples/input_keyword_search.json](examples/input_keyword_search.json) (`{"searchTerms": ["budget"], "maxItems": 5}`). Here the description and release notes are cut and the screenshot lists keep their first URL; [examples/budget_search_output.json](examples/budget_search_output.json) has the full rows.

```json
{
  "track_id": 942571931,
  "app_name": "EveryDollar: Budget Management",
  "developer": "The Lampo Group Incorporated",
  "bundle_id": "com.everydollar.EveryDollar",
  "category": "Finance",
  "categories": ["Finance", "Productivity"],
  "price": 0,
  "formatted_price": "Free",
  "currency": "USD",
  "is_free": true,
  "avg_rating": 4.73,
  "rating_count": 84287,
  "content_rating": "4+",
  "version": "2026.12.20",
  "release_date": "2015-02-28T01:46:45Z",
  "current_version_release_date": "2026-12-02T21:57:19Z",
  "min_os_version": "16.0",
  "app_url": "https://apps.apple.com/us/app/everydollar-budget-management/id942571931?uo=4",
  "developer_url": "https://apps.apple.com/us/developer/the-lampo-group-incorporated/id380709890?uo=4",
  "icon_url": "https://is1-ssl.mzstatic.com/image/thumb/Purple211/v4/15/17/7e/15177e63-2b4f-30d8-fb47-fb0dce5d0df7/AppIcon-0-0-1x_U007emarketing-0-11-0-85-220.png/512x512bb.jpg",
  "description": "EveryDollar is the personal budget app for any money goal: save money, pay off debt & more. Create quick budge…",
  "developer_id": 380709890,
  "seller_name": "The Lampo Group Incorporated",
  "developer_website": "https://www.ramseysolutions.com/ramseyplus/everydollar",
  "current_version_rating": 4.73,
  "current_version_rating_count": 84287,
  "file_size_bytes": 129309696,
  "languages": ["EN"],
  "primary_genre_id": 6015,
  "genre_ids": ["6015", "6007"],
  "advisories": [],
  "features": ["iosUniversal"],
  "release_notes": "Big update. Same mission: help you win with money. Fresh new design — cleaner, clearer, an…",
  "screenshot_urls": ["https://is1-ssl.mzstatic.com/image/thumb/PurpleSource221/v4/f7/ff/52/f7ff5229-9162-3dde-043c-40e5a87b921c/Ramsey_Solutions_EveryDollar_US_iOS_6.9_Screenshots_261023_V1_01.png/320x480bb.jpg"],
  "ipad_screenshot_urls": ["https://is1-ssl.mzstatic.com/image/thumb/PurpleSource211/v4/20/19/0d/20190dde-7a07-3898-ad75-87a84905ec10/Ramsey_Solutions_EveryDollar_US_iOS_13_Screenshots_261023_V1_01.png/360x480bb.jpg"],
  "chart_rank": null,
  "chart_name": null,
  "chart_genre": null,
  "search_term": "budget",
  "search_rank": 2,
  "search_matches": [{"term": "budget", "rank": 2}],
  "source": "search",
  "country": "us",
  "scraped_at": "2026-12-04T18:05:08Z"
}
```

How to read it: `search_rank` is the app's position in Apple's public iTunes Search API results for `search_term` in this run, and `search_matches` lists every search term of the run that found the app. `chart_rank` is filled for apps read from a chart. `source` says which input delivered the row (`app_id`, `chart` or `search`). `avg_rating` and `rating_count` are for the storefront in `country`. Fields Apple does not send for an app are `null`. With reviews on, each row also has `reviews` and `review_count_fetched`.

## Pricing

You pay per app row the run returns, on the actor's [pricing page](https://apify.com/flash_scraper/app-store-scraper/pricing) (prices as of 2026-12-04; the page is authoritative). The columns are Apify plans.

| What is charged | Free | Starter | Scale | Business |
|---|---|---|---|---|
| One app row (a search result, chart app or named app; its reviews ride inside it) | $3.00 / 1,000 | $2.70 / 1,000 | $2.40 / 1,000 | $2.10 / 1,000 |
| Actor start | none | none | none | none |
| Platform usage | Included | Included | Included | Included |

- Apify bills these charges to the Apify account whose token you use.
- The Apify Free plan includes $5 of monthly usage, which covers up to 1,666 app rows at $3.00 per 1,000.
- Examples on the Free plan: a 20-app keyword search $0.06; a full top-100 chart $0.30; reviews of 3 apps (up to 150 reviews) $0.009.
- A run that returns no rows costs nothing; apps Apple does not find in the storefront cost nothing.
- `--max-charge-usd` (or `max_total_charge_usd=` in Python) asks Apify to cap what one run may charge. The actor then delivers only the rows that cap covers (named apps and the top-ranked ones first) and says so in its status message.

## Limits

- **Up to 500 app rows per run.** Apple's search lists up to about 200 apps per keyword, so add more keywords for more apps. Each top chart lists at most 100 apps.
- **Reviews: the most recent 50 per app at most.** They come from Apple's public review feed for the chosen storefront, newest first. Some apps or storefronts have no reviews in that feed, and those rows get an empty `reviews` list. The actor does not read older reviews. If the run's time limit gets close, the remaining apps get `reviews: null`.
- **`search_rank` comes from Apple's public iTunes Search API**, not from the App Store app's own search screen. The actor asks Apple for about 30% more results than `maxItems` per keyword (at most 200), and Apple's order can shift with the size of that request, so keep `maxItems` fixed when you track positions over time.
- **Data is per storefront.** Prices, ratings, rating counts, charts and availability differ by country; run once per `country` for several markets.
- **iOS apps only.** The keyword search covers the iPhone/universal catalog or the iPad catalog; there is no Mac App Store option.
- **Not in the data:** download counts, revenue figures, keyword search volume and in-app purchase lists.
- **Only-new is filtered on your side** (`--only-new`, the recipes): Apify still bills every row the run returns.

## FAQ

### How do I get App Store top charts through an API?

Send `{"chart": "top_free", "genre": "games", "country": "us", "maxItems": 100}` (or `top_paid`, `top_grossing`, any of the 26 categories and any storefront) through the [curl call](#curl-one-http-call), the Python client or `python -m app_store_scraper_api --chart top_free --genre games`. Each row is one app with its `chart_rank`, price, rating, rating count and publisher. Apple lists at most 100 apps per chart.

### How do I scrape Apple App Store reviews?

Put the apps in `appIds` and turn on `includeReviews` with `reviewsPerApp` up to 50, or run `python -m app_store_scraper_api --app 389801252 --rows reviews --reviews-per-app 50 --out reviews.csv` for one CSV row per review. You get each app's most recent reviews in the storefront, with rating, title, body, author, app version and date. For a daily feed of new reviews, use [recipes/daily-new-reviews.yml](recipes/daily-new-reviews.yml).

### How much does the App Store scraper API cost?

$3.00 per 1,000 app rows on the Apify Free plan ($0.003 per app), less on paid Apify plans, with platform usage included and no start fee. Reviews do not add rows: they ride inside the app row. The Free plan's $5 monthly usage covers up to 1,666 app rows. A run that returns nothing costs nothing.

### Do I need an Apple developer account, an API key or a proxy?

No. The actor reads Apple's public iTunes Search and Lookup API, the top-chart RSS feeds and the customer-review RSS feed, with no Apple account, key or proxy. You need an Apify account and its API token, because the run happens on Apify and Apify bills it to that account.

### Can I get only the new reviews or new chart entries every day?

Yes, with the GitHub Actions workflows in [recipes/](recipes/), or locally with `--only-new state.json`. The client remembers the review ids and App Store ids it has returned and writes only rows it has not seen before. The filter runs after the actor run, so every row the run returns is still billed.

### Which countries does it cover?

Any App Store storefront by its two-letter code (`us`, `gb`, `de`, `fr`, `jp`, ...; `uk` and `usa` are read as `gb` and `us`). Prices come in the storefront's currency, and ratings, rating counts and charts are those of that storefront. A code Apple does not serve returns no rows and is not charged.

## Other ways to run it

- **No code:** open the [actor page](https://apify.com/flash_scraper/app-store-scraper) and run it in Apify Console, where the results export to CSV, JSON or Excel.
- **AI agents (Claude, ChatGPT, Cursor):** connect the Apify MCP server at `https://mcp.apify.com?tools=flash_scraper/app-store-scraper` with your Apify token.

## Development

```text
app_store_scraper_api/  client.py (Apify REST client, CSV/JSON writers, only-new state) and cli.py
tests/                  unit tests against a local fake of the Apify API: no network, no token
examples/               the real output rows, example inputs, the apify-client quick start
recipes/                daily GitHub Actions workflows (copy them to .github/workflows/)
```

Run the tests from the repository root with `python -m unittest discover -s tests` (Python 3.9 or newer).

## License

[MIT](LICENSE)
