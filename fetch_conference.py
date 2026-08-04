#!/usr/bin/env python
"""
Paper Radar - Fetch accepted papers from a single OpenReview conference.

Usage:
    python fetch_conference.py ICLR.cc/2026/Conference
    python fetch_conference.py NeurIPS.cc/2025/Conference --dry-run
    python fetch_conference.py ICLR.cc/2026/Conference --oral-only
"""

import json
import os
import argparse
from datetime import datetime, timezone

import openreview

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_DIR = os.path.join(SCRIPT_DIR, "output")


def fetch_accepted(client, venue_id, oral_only=False):
    """Fetch accepted papers from a venue using venueid content filter.

    On OpenReview API v2, accepted papers have venueid = exact venue ID
    (e.g. 'ICLR.cc/2026/Conference'), while rejected ones have
    '_Rejected_Submission' suffix and withdrawn have '_Withdrawn_Submission'.
    """
    print(f"  Fetching accepted papers from {venue_id}...", flush=True)

    notes = client.get_all_notes(content={"venueid": venue_id})
    print(f"  Found {len(notes)} accepted papers total", flush=True)

    papers = []
    venue_counts = {}

    for note in notes:
        content = note.content or {}

        # Track venue subtypes (Poster/Oral/Spotlight)
        venue_label = content.get("venue", {})
        if isinstance(venue_label, dict):
            venue_label = venue_label.get("value", "")
        venue_counts[venue_label] = venue_counts.get(venue_label, 0) + 1

        # Filter oral-only if requested
        if oral_only and "Oral" not in str(venue_label):
            continue

        title = content.get("title", {})
        abstract = content.get("abstract", {})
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
            "venue_type": str(venue_label),  # e.g. "ICLR 2026 Oral", "ICLR 2026 Poster"
        })

    # Print breakdown
    for vt, count in sorted(venue_counts.items(), key=lambda x: -x[1]):
        print(f"    {vt}: {count}", flush=True)

    return papers


def main():
    parser = argparse.ArgumentParser(
        description="Fetch accepted papers from a single OpenReview conference"
    )
    parser.add_argument("venue", type=str,
                        help="OpenReview venue ID, e.g. ICLR.cc/2026/Conference")
    parser.add_argument("--oral-only", action="store_true",
                        help="Only fetch oral/spotlight papers")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print stats and sample titles only")
    parser.add_argument("--output", type=str, default=None,
                        help="Override output file path")
    args = parser.parse_args()

    # Build a short name from venue ID for filenames
    # e.g. "ICLR.cc/2026/Conference" -> "iclr2026"
    parts = args.venue.split("/")
    short_name = parts[0].split(".")[0].lower() + parts[1] if len(parts) >= 2 else args.venue.lower()

    # OpenReview API v2 client
    client = openreview.api.OpenReviewClient(
        baseurl="https://api2.openreview.net"
    )
    client.headers["User-Agent"] = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )

    papers = fetch_accepted(client, args.venue, oral_only=args.oral_only)

    suffix = "_oral" if args.oral_only else ""
    print(f"\nAccepted papers fetched: {len(papers)}{' (oral only)' if args.oral_only else ''}")

    if args.dry_run:
        print("\n[Dry run] Sample titles:")
        for p in papers[:10]:
            print(f"  [{p['venue_type']}] {p['title'][:80]}")
        return

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    output_file = args.output or os.path.join(OUTPUT_DIR, f"conference_{short_name}{suffix}.json")

    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(papers, f, ensure_ascii=False, indent=2)

    print(f"Saved to: {output_file}")


if __name__ == "__main__":
    main()
