"""Command line entry point: `python -m serp_parser run`."""

from __future__ import annotations

import argparse
import csv
import logging
import os
import sys
from pathlib import Path

from .config import load_settings
from .db import Database
from .pipeline import Pipeline
from .reports import SERP_COLUMNS, SITE_COLUMNS, position_history, serp_rows, site_rows

# Defaults for the cost estimate; override in .env if your plan differs.
SERP_PRICE = {"serpapi": 0.025, "serper": 0.001, "mock": 0.0}  # USD per request (SerpApi Starter: $25 / 1000)
LLM_PRICE = {"anthropic": (0.10, 0.50), "openai": (0.25, 2.00), "mock": (0.0, 0.0)}  # USD per 1M tokens in/out


def estimate_cost(serp_provider: str, llm_provider: str, serp_requests: int, tok_in: int, tok_out: int) -> float:
    serp = float(os.getenv("SERP_COST_PER_REQUEST", SERP_PRICE.get(serp_provider, 0)))
    p_in, p_out = LLM_PRICE.get(llm_provider, (0, 0))
    p_in = float(os.getenv("LLM_INPUT_PRICE_PER_M", p_in))
    p_out = float(os.getenv("LLM_OUTPUT_PRICE_PER_M", p_out))
    return serp_requests * serp + tok_in / 1e6 * p_in + tok_out / 1e6 * p_out


def _write_csv(path: Path, header: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=header, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def cmd_run(args, settings) -> int:
    db = Database(settings.db_path)
    stats = Pipeline(settings, db).run(
        run_date=args.date, export=not args.dry_run, label=not args.skip_llm,
        keywords_filter=args.keyword, label_limit=args.limit, collect=not args.relabel_only,
    )
    cost = estimate_cost(settings.serp_provider, settings.llm_provider, stats.serp_requests,
                         stats.llm_input_tokens, stats.llm_output_tokens)
    print(
        f"\nRun {stats.run_id} ({stats.run_date})\n"
        f"  keywords: {stats.keywords}  SERP rows: {stats.results}  URLs labeled: {stats.labeled}/{stats.new_urls}\n"
        f"  LLM tokens: {stats.llm_input_tokens} in / {stats.llm_output_tokens} out\n"
        f"  errors: {stats.errors}{'  failed keywords: ' + ', '.join(stats.failed_keywords) if stats.failed_keywords else ''}\n"
        f"  estimated cost: ${cost:.4f}  (SERP={settings.serp_provider}, LLM={settings.llm_provider})\n"
        f"  database: {settings.db_path}"
    )
    if args.csv:
        cmd_export(argparse.Namespace(csv=args.csv, sheets=False), settings, db)
    return 0 if stats.results else 1


def cmd_export(args, settings, db: Database | None = None) -> int:
    db = db or Database(settings.db_path)
    if args.csv:
        out = Path(args.csv)
        _write_csv(out / "serp.csv", SERP_COLUMNS, serp_rows(db))
        _write_csv(out / "sites.csv", SITE_COLUMNS, site_rows(db))
        header, hist = position_history(db)
        _write_csv(out / "position_history.csv", header, hist)
        print(f"CSV written to {out}/")
    if getattr(args, "sheets", False):
        if not settings.sheets_enabled:
            print("Set GOOGLE_SHEET_ID and GOOGLE_SERVICE_ACCOUNT_FILE in .env first", file=sys.stderr)
            return 2
        from .sheets import export_to_sheets
        print("Exported:", export_to_sheets(settings, db))
    return 0


def cmd_site(args, settings) -> int:
    from .site import build_site
    path = build_site(Database(settings.db_path), Path(args.out))
    print(f"Static dashboard written to {path}")
    return 0


def cmd_status(args, settings) -> int:
    db = Database(settings.db_path)
    runs = db.query("SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (args.n,))
    if not runs:
        print("No runs yet. Start with: python -m serp_parser run")
        return 0
    for r in runs:
        cost = estimate_cost(r["serp_provider"], r["llm_provider"], r["serp_requests"] or 0,
                             r["llm_input_tokens"] or 0, r["llm_output_tokens"] or 0)
        print(f"{r['run_id']:<22} {r['status']:<8} rows={r['results']:<4} labeled={r['labeled']:<4} "
              f"errors={r['errors']:<3} ${cost:.4f}  {r['serp_provider']}/{r['llm_provider']}")
    errs = db.query("SELECT stage, target, message FROM errors WHERE run_id = ? LIMIT 20", (runs[0]["run_id"],))
    for e in errs:
        print(f"  ! [{e['stage']}] {e['target']}: {e['message'][:140]}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="serp_parser", description="Google.ca mobile top-10 SERP parser")
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--env", help="path to .env file (default: ./.env)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="collect SERP, label new URLs, export to Google Sheets")
    p_run.add_argument("--date", help="snapshot date YYYY-MM-DD (default: today in RUN_TIMEZONE)")
    p_run.add_argument("--dry-run", action="store_true", help="do not write to Google Sheets")
    p_run.add_argument("--skip-llm", action="store_true", help="only collect SERP positions")
    p_run.add_argument("--keyword", action="append", help="run only this keyword (repeatable)")
    p_run.add_argument("--limit", type=int, help="label at most N new URLs (for a cheap test run)")
    p_run.add_argument("--csv", help="also write CSV files to this directory")
    p_run.add_argument("--relabel-only", action="store_true",
                       help="skip SERP collection, only (re)label URLs of the latest stored SERP")

    p_exp = sub.add_parser("export", help="re-export the database without collecting anything")
    p_exp.add_argument("--sheets", action="store_true", help="write to Google Sheets")
    p_exp.add_argument("--csv", help="write CSV files to this directory")

    p_site = sub.add_parser("site", help="build the static web dashboard (index.html) for GitHub Pages")
    p_site.add_argument("--out", default="site", help="output directory (default: site/)")

    p_st = sub.add_parser("status", help="show recent runs, cost and errors")
    p_st.add_argument("-n", type=int, default=10)

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("httpx", "httpcore", "anthropic", "openai", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    settings = load_settings(args.env)

    if args.cmd == "run":
        return cmd_run(args, settings)
    if args.cmd == "export":
        return cmd_export(args, settings)
    if args.cmd == "site":
        return cmd_site(args, settings)
    return cmd_status(args, settings)


if __name__ == "__main__":
    sys.exit(main())
