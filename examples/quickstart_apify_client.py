"""Quick start: run the App Store Scraper actor with the official apify-client package.

    pip install apify-client        # version 3 or later (needs Python 3.11+)
    export APIFY_TOKEN=<your Apify API token>
    python examples/quickstart_apify_client.py

The run happens on your Apify account and Apify bills it there (per app row).
"""
import os

from apify_client import ApifyClient

client = ApifyClient(os.environ["APIFY_TOKEN"])
run = client.actor("flash_scraper/app-store-scraper").call(
    run_input={"searchTerms": ["budget"], "country": "us", "maxItems": 5})
for app in client.dataset(run.default_dataset_id).iterate_items():
    print(app["search_rank"], app["app_name"], app["avg_rating"], app["rating_count"])
