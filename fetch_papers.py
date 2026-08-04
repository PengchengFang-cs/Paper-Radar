#!/usr/bin/env python
"""
Paper Radar - Fetch recent arXiv papers matching research interests.

Usage:
    python fetch_papers.py              # Use config.yaml defaults
    python fetch_papers.py --days 1     # Override days
    python fetch_papers.py --raw        # Fetch ALL papers (no keyword filter)
    python fetch_papers.py --dry-run    # Show stats without saving
"""

import arxiv
import json
import os
import sys
import argparse
from datetime import datetime, timedelta, timezone

import yaml

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(SCRIPT_DIR, "config.yaml")
OUTPUT_DIR = os.path.join(SCRIPT_DIR, "output")


def load_config():
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def matches_keywords(text, keywords):
    """Check if text contains any keyword (case-insensitive)."""
    text_lower = text.lower()
    for kw in keywords:
        if kw.lower() in text_lower:
            return True
    return False


def fetch_papers(categories, keywords, days, max_papers, end_date=None):
    if end_date is None:
        end_date = datetime.now(timezone.utc)
    start_date = end_date - timedelta(days=days)
    start_str = start_date.strftime("%Y%m%d%H%M")
    end_str = end_date.strftime("%Y%m%d%H%M")

    print(f"Fetching papers from {start_date:%Y-%m-%d} to {end_date:%Y-%m-%d}")
    print(f"Categories: {', '.join(categories)}")
    print(f"Keywords: {len(keywords)} configured")
    print()

    client = arxiv.Client(page_size=200, delay_seconds=3.0, num_retries=3)
    unique_papers = {}

    for cat in categories:
        query = f"cat:{cat} AND submittedDate:[{start_str} TO {end_str}]"
        search = arxiv.Search(
            query=query,
            max_results=None,
            sort_by=arxiv.SortCriterion.SubmittedDate,
            sort_order=arxiv.SortOrder.Descending,
        )

        cat_total = 0
        cat_matched = 0
        try:
            for r in client.results(search):
                cat_total += 1
                pid = r.get_short_id()
                if pid in unique_papers:
                    continue

                title = r.title.replace("\n", " ").strip()
                abstract = r.summary.replace("\n", " ").strip()
                text = f"{title} {abstract}"

                if keywords and not matches_keywords(text, keywords):
                    continue

                unique_papers[pid] = {
                    "id": pid,
                    "title": title,
                    "abstract": abstract,
                    "authors": [a.name for a in r.authors[:10]],  # Cap at 10
                    "primary_category": r.primary_category,
                    "categories": r.categories,
                    "published": str(r.published),
                    "pdf_url": r.pdf_url or "",
                    "abs_url": r.entry_id or "",
                }
                cat_matched += 1

                if cat_total % 500 == 0:
                    print(f"  [{cat}] scanned {cat_total}, matched {cat_matched}...",
                          flush=True)

        except Exception as e:
            print(f"  [{cat}] Error after {cat_total} papers: {e}", flush=True)

        print(f"  [{cat}] scanned {cat_total} -> matched {cat_matched}", flush=True)

        if len(unique_papers) >= max_papers:
            print(f"  Reached max_papers limit ({max_papers}), stopping.", flush=True)
            break

    papers = list(unique_papers.values())[:max_papers]
    print(f"\nTotal unique papers after filtering: {len(papers)}")
    return papers


def main():
    parser = argparse.ArgumentParser(description="Fetch arXiv papers matching research interests")
    parser.add_argument("--days", type=int, default=None, help="Override days to look back")
    parser.add_argument("--raw", action="store_true", help="Fetch ALL papers without keyword filtering (for hybrid retrieval pipeline)")
    parser.add_argument("--dry-run", action="store_true", help="Print stats only, don't save")
    parser.add_argument("--output", type=str, default=None, help="Override output file path")
    parser.add_argument("--end-date", type=str, default=None,
                        help="End date YYYY-MM-DD (UTC, inclusive). Window = [end-date - days, end-date]. Defaults to today.")
    parser.add_argument("--date-stamp", type=str, default=None,
                        help="Override the date stamp used in the default output filename (raw_papers_{stamp}.json).")
    args = parser.parse_args()

    config = load_config()
    categories = config.get("categories", ["cs.AI"])
    keywords = [] if args.raw else config.get("keywords", [])
    days = args.days or config.get("days", 2)
    max_papers = config.get("max_papers", 150) if not args.raw else config.get("raw_max_papers", 5000)

    end_date = None
    if args.end_date:
        end_date = datetime.strptime(args.end_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)

    papers = fetch_papers(categories, keywords, days, max_papers, end_date=end_date)

    if args.dry_run:
        print("\n[Dry run] Not saving. Sample titles:")
        for p in papers[:5]:
            print(f"  - {p['title'][:80]}")
        return

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    if args.date_stamp:
        date_str = args.date_stamp
    elif args.end_date:
        date_str = args.end_date
    else:
        date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if args.raw:
        default_name = f"raw_papers_{date_str}.json"
    else:
        default_name = f"papers_{date_str}.json"
    output_file = args.output or os.path.join(OUTPUT_DIR, default_name)

    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(papers, f, ensure_ascii=False, indent=2)

    print(f"Saved to: {output_file}")


if __name__ == "__main__":
    main()
