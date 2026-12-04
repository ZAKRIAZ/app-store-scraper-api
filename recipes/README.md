# Daily App Store watches with GitHub Actions

Two ready-made workflows that run the App Store Scraper actor once a day on your own Apify account and save **only the rows that are new since the last run** as a CSV artifact:

| Workflow | What lands in the CSV each day |
|---|---|
| [daily-new-reviews.yml](daily-new-reviews.yml) | New customer reviews of the apps you list (one row per review: rating, title, body, author, app version, date) |
| [daily-top-chart-new-apps.yml](daily-top-chart-new-apps.yml) | Apps that entered a top chart you pick (Top Free, Top Paid or Top Grossing, by category and country) |

## Setup

1. **Get the client into a repository you own.** Fork this repository, or copy its `app_store_scraper_api/` folder into your own repository. The workflows run `python -m app_store_scraper_api` from the repository root; the client uses only the Python standard library, so nothing is installed.
2. **Copy a workflow** from `recipes/` to `.github/workflows/` in that repository. GitHub only runs workflow files that live in `.github/workflows/`.
3. **Add your Apify API token as a secret** named `APIFY_TOKEN`: repository **Settings > Secrets and variables > Actions > New repository secret**. Create the token in Apify Console under **Settings > API & Integrations**.
4. **Edit the `python -m app_store_scraper_api` lines**: your apps (`--app`: App Store id, App Store URL or bundle id), or your chart (`--chart`, `--genre`, `--country`, `--max-items`).
5. **In a fork, enable workflows** in the **Actions** tab. When a public repository is forked, GitHub turns scheduled workflows off in the fork until you enable them.
6. Run it once by hand: **Actions > the workflow > Run workflow**. The CSV is under **Artifacts** on the run's page.

## How "only new" works

The actor has no only-new input of its own, so the filter runs inside the workflow, after the actor run:

1. `actions/cache/restore` brings back `.app-store-state/`, the list of rows seen by earlier runs.
2. The client runs the actor, then `--only-new .app-store-state/<file>.json` drops every row whose key is already in that list and adds the rest. A review's key is its App Store review id; an app's key is its App Store id. Both include the storefront country.
3. `actions/cache/save` stores the updated list under a new key, and `actions/upload-artifact` uploads the CSV when it has at least one row (the step output `rows` holds the count).

What follows from that:

- **The filter does not lower the bill.** Apify bills every app row the actor run returns; the filter only decides what goes into the CSV.
- **The first run has an empty list,** so its CSV holds every row that run returned.
- **GitHub deletes a cache that has not been used for 7 days.** If the workflow stops for longer, the next run starts with an empty list again.
- **A row is reported once.** An app that leaves the chart and comes back later is not reported again. Delete the workflow's caches (Actions > Caches) to start over.
- **Reviews:** each run reads at most the 50 most recent reviews per app (`--reviews-per-app 50`, the actor's maximum). An app that gets more than 50 reviews in the storefront between two runs loses the overflow; run the workflow more often for such apps.

## Cost

Each run starts the actor on Apify with your token, and **Apify bills your Apify account** per app row, at the price on the actor's [pricing page](https://apify.com/flash_scraper/app-store-scraper/pricing). At the Apify Free plan price of $3.00 per 1,000 rows:

- `daily-new-reviews.yml` with 2 apps: 2 rows a run ($0.006), whatever the number of reviews, because the reviews ride inside the app rows.
- `daily-top-chart-new-apps.yml` with `--max-items 25`: up to 25 rows a run (up to $0.075).

`--max-charge-usd 0.10` asks Apify to stop each run from charging more than $0.10; when that limit is lower than the rows a run would return, the actor delivers only the rows the limit covers and says so in its status message. Raise it if you list more apps or a bigger chart.

## Schedules

The workflows run once a day at a fixed UTC minute (`cron` in the `on.schedule` block) and can be started by hand. GitHub can start scheduled runs late when Actions is busy, runs schedules only on the default branch, and turns scheduled workflows off in a public repository after 60 days without repository activity.
