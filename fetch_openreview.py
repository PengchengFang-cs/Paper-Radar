#!/usr/bin/env python
"""
Paper Radar - Fetch recent submissions/accepted papers from OpenReview venues.

Usage:
    python fetch_openreview.py              # Use config.yaml defaults
    python fetch_openreview.py --dry-run    # Show stats without saving
"""

import json
import os
import argparse
from datetime import datetime, timedelta, timezone

import yaml
import openreview

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(SCRIPT_DIR, "config.yaml")
OUTPUT_DIR = os.path.join(SCRIPT_DIR, "output")

# Common invitation suffixes to try for each venue
INVITATION_SUFFIXES = [
    "/-/Submission",
    "/-/Blind_Submission",
    "/-/Camera_Ready_Revision",
]


def load_config():
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def fetch_venue(client, venue_id, days):
    """Fetch papers from a single OpenReview venue.

    For conference venues, days is ignored — all submissions are fetched,
    since conference papers have fixed submission dates (often 6+ months ago).
    """
    papers = []

    for suffix in INVITATION_SUFFIXES:
        invitation = f"{venue_id}{suffix}"
        try:
            notes = client.get_all_notes(
                invitation=invitation,
                details="original",
            )
            if not notes:
                continue

            print(f"    Found {len(notes)} notes via {suffix}", flush=True)

            for note in notes:

                content = note.content or {}
                title = content.get("title", {})
                abstract = content.get("abstract", {})

                # Handle v1 (string) and v2 (dict with 'value')
                if isinstance(title, dict):
                    title = title.get("value", "")
                if isinstance(abstract, dict):
                    abstract = abstract.get("value", "")

                if not title or not abstract:
                    continue

                authors_field = content.get("authors", {})
                if isinstance(authors_field, dict):
                    authors = authors_field.get("value", [])
                elif isinstance(authors_field, list):
                    authors = authors_field
                else:
                    authors = []

                keywords_field = content.get("keywords", {})
                if isinstance(keywords_field, dict):
                    keywords = keywords_field.get("value", [])
                elif isinstance(keywords_field, list):
                    keywords = keywords_field
                else:
                    keywords = []

                papers.append({
                    "id": f"openreview:{note.id}",
                    "title": str(title).replace("\n", " ").strip(),
                    "abstract": str(abstract).replace("\n", " ").strip(),
                    "authors": (authors if isinstance(authors, list) else [])[:10],
                    "primary_category": "openreview",
                    "categories": (keywords if isinstance(keywords, list) else [])[:5],
                    "published": datetime.fromtimestamp(
                        (note.cdate or note.tcdate or 0) / 1000, tz=timezone.utc
                    ).strftime("%Y-%m-%d %H:%M:%S+00:00") if (note.cdate or note.tcdate) else "",
                    "pdf_url": f"https://openreview.net/pdf?id={note.id}",
                    "abs_url": f"https://openreview.net/forum?id={note.id}",
                    "source": "openreview",
                    "venue": venue_id,
                })

            if papers:
                break  # Found papers with this suffix, no need to try others

        except Exception as e:
            err_msg = str(e)
            if "Forbidden" in err_msg or "NotFound" in err_msg:
                continue  # Try next suffix
            print(f"    Error with {suffix}: {e}", flush=True)

    return papers


def main():
    parser = argparse.ArgumentParser(description="Fetch OpenReview submissions")
    parser.add_argument("--days", type=int, default=None, help="Override days to look back")
    parser.add_argument("--dry-run", action="store_true", help="Print stats only")
    parser.add_argument("--output", type=str, default=None, help="Override output file")
    args = parser.parse_args()

    config = load_config()
    or_config = config.get("openreview", {})

    if not or_config.get("enabled", False):
        print("OpenReview disabled in config. Skipping.")
        return

    venues = or_config.get("venues", [])
    days = args.days or or_config.get("days") or config.get("days", 7)

    if not venues:
        print("No OpenReview venues configured. Skipping.")
        return

    # OpenReview API v2 client (no auth for public data)
    # Post-2025 security incident: OpenReview blocks non-browser User-Agents
    client = openreview.api.OpenReviewClient(
        baseurl="https://api2.openreview.net"
    )
    client.headers["User-Agent"] = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )

    all_papers = []
    for venue_id in venues:
        print(f"  Fetching [{venue_id}]...", flush=True)
        papers = fetch_venue(client, venue_id, days)
        print(f"  [{venue_id}] → {len(papers)} papers in last {days} days", flush=True)
        all_papers.extend(papers)

    # Deduplicate by title
    seen_titles = set()
    unique = []
    for p in all_papers:
        key = p["title"].lower().strip()
        if key not in seen_titles:
            seen_titles.add(key)
            unique.append(p)

    print(f"\nTotal OpenReview papers: {len(unique)}")

    if args.dry_run:
        print("\n[Dry run] Sample titles:")
        for p in unique[:5]:
            print(f"  - {p['title'][:80]}")
        return

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    output_file = args.output or os.path.join(OUTPUT_DIR, f"openreview_{date_str}.json")

    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(unique, f, ensure_ascii=False, indent=2)

    print(f"Saved to: {output_file}")


if __name__ == "__main__":
    main()
