"""Command line for the App Store Scraper actor on Apify.

    python -m app_store_scraper_api --search budget --max-items 20 --out budget-apps.csv

Run with --help for every option. Every run except --dry-run starts the actor on Apify with
the token in APIFY_TOKEN, and Apify bills that account per app row.

Exit codes: 0 the run succeeded (also with zero rows: the actor's status message says why),
1 Apify API error, 2 bad arguments or no token, 3 the run ended FAILED, ABORTED or TIMED-OUT
(the rows it delivered before that are still written).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List, Optional, Sequence

from . import __version__
from .client import (
    ACTOR_ID,
    ACTOR_URL,
    APP_COLUMNS,
    CHARTS,
    GENRES,
    MAX_ITEMS_LIMIT,
    REVIEW_COLUMNS,
    REVIEWS_PER_APP_LIMIT,
    ApifyError,
    AppStoreScraper,
    RunFailedError,
    SeenStore,
    build_input,
    has_source,
    review_rows,
    validate_input,
    write_csv,
    write_json,
    write_jsonl,
)

EXAMPLES = """\
examples:
  %(prog)s --search budget --max-items 20 --out budget-apps.csv
  %(prog)s --chart top_grossing --genre finance --country gb --max-items 50 --out finance-gb.csv
  %(prog)s --app 389801252 --app com.spotify.client --rows reviews --out reviews.csv
  %(prog)s --app 389801252 --rows reviews --only-new seen.json --out new-reviews.csv
  %(prog)s --chart top_free --genre games --dry-run

Every run except --dry-run starts the actor flash_scraper/app-store-scraper on Apify with the
token in APIFY_TOKEN, and Apify bills that account per app row the run returns.
"""


def build_parser(prog: str = "app-store-scraper") -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=prog,
        description=("Apple App Store keyword search results, top charts and recent reviews as "
                     f"JSON or CSV, through the App Store Scraper actor on Apify ({ACTOR_URL})."),
        epilog=EXAMPLES,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    what = parser.add_argument_group("what to scrape (combine freely)")
    what.add_argument("-s", "--search", action="append", metavar="TERM",
                      help="keyword to search; repeat for more keywords")
    what.add_argument("-a", "--app", action="append", metavar="APP",
                      help="App Store id (389801252), App Store URL or bundle id "
                           "(com.burbn.instagram); repeat for more apps")
    what.add_argument("--chart", choices=CHARTS, help="read a ranked top chart (Apple lists "
                                                      "at most 100 apps)")
    what.add_argument("--genre", choices=GENRES, metavar="GENRE",
                      help="chart category, one of: " + ", ".join(GENRES)
                           + " (default on the actor: all)")
    what.add_argument("--input", metavar="FILE",
                      help="actor input as a JSON file; the flags given here override its keys")

    options = parser.add_argument_group("input options")
    options.add_argument("-c", "--country", metavar="CC",
                         help="two-letter storefront code such as us, gb, de "
                              "(default on the actor: us)")
    options.add_argument("--ipad", action="store_true",
                         help="search the iPad catalog instead of iPhone/universal apps")
    options.add_argument("-n", "--max-items", type=int, metavar="N",
                         help=f"max app rows, 1-{MAX_ITEMS_LIMIT} (default on the actor: 100; "
                              "with only --app: the number of apps named)")
    options.add_argument("--reviews", action="store_true",
                         help="attach recent reviews to every app row")
    options.add_argument("--reviews-per-app", type=int, metavar="N",
                         help=f"recent reviews per app, 1-{REVIEWS_PER_APP_LIMIT} "
                              "(default on the actor: 20)")
    options.add_argument("--full-description", action="store_true",
                         help="full description and release notes instead of ~500 characters")

    output = parser.add_argument_group("output")
    output.add_argument("--rows", choices=("apps", "reviews"), default="apps",
                        help="apps: one row per app (default); reviews: one row per review "
                             "(turns --reviews on)")
    output.add_argument("-o", "--out", metavar="FILE",
                        help="write to FILE; .csv, .json or .jsonl picks the format "
                             "(default: JSON on stdout)")
    output.add_argument("--format", choices=("json", "jsonl", "csv"),
                        help="output format (overrides the --out extension)")
    output.add_argument("--only-new", metavar="STATE_FILE",
                        help="keep only rows that earlier runs with the same state file did not "
                             "return, then remember them (rows are still billed by the run)")

    run = parser.add_argument_group("run")
    run.add_argument("--max-charge-usd", type=float, metavar="USD",
                     help="the most this run may charge your Apify account (maxTotalChargeUsd)")
    run.add_argument("--timeout", type=int, metavar="SECS",
                     help="run timeout in seconds (default: the actor's, 3600)")
    run.add_argument("--actor-id", default=ACTOR_ID, metavar="ID",
                     help="Apify actor to call (default: %(default)s)")
    run.add_argument("--dry-run", action="store_true",
                     help="print the actor input and exit: no token needed, nothing runs")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _run_input(args: argparse.Namespace) -> Dict[str, Any]:
    base: Dict[str, Any] = {}
    if args.input:
        with open(args.input, encoding="utf-8") as fh:
            base = json.load(fh)
        if not isinstance(base, dict):
            raise ValueError(f"{args.input} must hold a JSON object (the actor input)")
    flags = build_input(
        search_terms=args.search,
        app_ids=args.app,
        chart=args.chart,
        genre=args.genre,
        country=args.country,
        entity="iPadSoftware" if args.ipad else None,
        max_items=args.max_items,
        include_reviews=True if (args.reviews or args.rows == "reviews") else None,
        reviews_per_app=args.reviews_per_app,
        full_description=True if args.full_description else None,
    )
    run_input = {**base, **flags}
    # Only --app given: return every app named, not the actor's default of 100.
    if (args.app and "maxItems" not in run_input and not run_input.get("searchTerms")
            and run_input.get("chart") in (None, "none")):
        run_input["maxItems"] = max(1, min(len(run_input.get("appIds") or []), MAX_ITEMS_LIMIT))
    unknown = validate_input(run_input)
    for key in unknown:
        print(f"note: the actor's input schema has no field {key!r}; the actor ignores it",
              file=sys.stderr)
    if not has_source(run_input):
        raise ValueError("say what to scrape: --search TERM, --app APP, --chart CHART "
                         "or --input FILE")
    return run_input


def _output_format(args: argparse.Namespace) -> str:
    if args.format:
        return args.format
    if args.out:
        ext = os.path.splitext(args.out)[1].lower()
        return {".csv": "csv", ".jsonl": "jsonl", ".ndjson": "jsonl"}.get(ext, "json")
    return "json"


def _write(rows: List[Dict[str, Any]], fmt: str, out: Optional[str],
           columns: Sequence[str]) -> None:
    if out:
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    target: Any = out if out else sys.stdout
    if fmt == "csv":
        write_csv(rows, target, columns=columns)
    elif fmt == "jsonl":
        write_jsonl(rows, target)
    else:
        write_json(rows, target)


def _github_outputs(rows: int, summary: str) -> None:
    """Inside GitHub Actions, expose the row count as a step output and add a summary line."""
    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as fh:
            fh.write(f"rows={rows}\n")
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(f"**App Store Scraper:** {summary}\n")


def main(argv: Optional[Sequence[str]] = None, prog: str = "app-store-scraper") -> int:
    parser = build_parser(prog)
    args = parser.parse_args(argv)
    for name in ("max_items", "reviews_per_app", "timeout"):
        value = getattr(args, name)
        if value is not None and value < 1:
            parser.error(f"--{name.replace('_', '-')} must be 1 or more")
    if args.max_charge_usd is not None and args.max_charge_usd <= 0:
        parser.error("--max-charge-usd must be more than 0")
    try:
        run_input = _run_input(args)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    if run_input.get("genre") and run_input.get("chart") in (None, "none"):
        print("note: --genre only applies together with --chart", file=sys.stderr)

    actor_id = args.actor_id.strip().replace("/", "~")
    if args.dry_run:
        print(json.dumps({"actor": actor_id, "input": run_input,
                          "maxTotalChargeUsd": args.max_charge_usd}, indent=2))
        return 0

    store = None
    if args.only_new:
        try:   # read the state before anything is run or billed
            store = SeenStore(args.only_new)
        except (OSError, ValueError) as exc:
            print(f"error: cannot read the --only-new state file: {exc}", file=sys.stderr)
            return 2

    try:
        scraper = AppStoreScraper(actor_id=actor_id)
    except ApifyError as exc:   # no token
        print(f"error: {exc}", file=sys.stderr)
        return 2

    exit_code = 0
    print(f"Running {actor_id} on Apify (billed to your Apify account)...", file=sys.stderr)
    try:
        rows = scraper.run(run_input, max_total_charge_usd=args.max_charge_usd,
                           timeout_secs=args.timeout)
    except RunFailedError as exc:
        print(f"error: {exc}", file=sys.stderr)
        if exc.run.get("consoleUrl"):
            print(f"Run in Apify Console: {exc.run['consoleUrl']}", file=sys.stderr)
        if not exc.items:
            return 3
        print(f"Writing the {len(exc.items)} row(s) the run delivered before it ended.",
              file=sys.stderr)
        rows, exit_code = exc.items, 3
    except ApifyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    run = scraper.last_run or {}
    app_rows = len(rows)
    if args.rows == "reviews":
        rows = review_rows(rows)
    returned = len(rows)
    if store is not None:
        rows = store.select_new(rows)
    _write(rows, _output_format(args), args.out,
           REVIEW_COLUMNS if args.rows == "reviews" else APP_COLUMNS)
    if store is not None:
        store.save()   # only after the output is written, so no row is lost on a write error

    summary = f"run {run.get('id')} {run.get('status')}, {app_rows} app row(s)"
    if args.rows == "reviews":
        summary += f", {returned} review(s)"
    if store is not None:
        summary += f", {len(rows)} new"
    if args.out:
        summary += f" -> {args.out}"
    print(summary[0].upper() + summary[1:], file=sys.stderr)
    if run.get("statusMessage"):
        print(f"Actor status: {run['statusMessage']}", file=sys.stderr)
    if run.get("consoleUrl") and exit_code == 0:
        print(f"Run in Apify Console: {run['consoleUrl']}", file=sys.stderr)
    _github_outputs(len(rows), summary)
    return exit_code


if __name__ == "__main__":   # pragma: no cover
    sys.exit(main())
