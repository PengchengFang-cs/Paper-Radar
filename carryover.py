#!/usr/bin/env python
"""
Paper Radar - Carryover mechanism.

Saves high-scoring papers from current run and merges them into the next run's
candidate pool so good papers aren't lost between daily batches.

Usage:
    python carryover.py save  --scored scored_DATE.json   # Save high-scoring papers
    python carryover.py merge --candidates candidates.json # Merge carryover into candidates
"""

import json
import os
import re
import argparse
from datetime import datetime, timezone

import yaml

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(SCRIPT_DIR, "config.yaml")
OUTPUT_DIR = os.path.join(SCRIPT_DIR, "output")
CARRYOVER_FILE = os.path.join(OUTPUT_DIR, "carryover.json")


def load_config():
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def base_id(paper_id):
    """arXiv id without the version suffix — a v2 must not evade dedup."""
    return re.sub(r"v\d+$", "", paper_id or "")


def save_carryover(scored_file, min_relevance=None):
    """Save high-scoring papers for next run.

    Graduation rule (2026-08-04): a paper is carried at most ONCE. A pool
    entry whose carried_from is from an EARLIER day has already appeared in
    two reports (debut + one carryover) and is dropped. Entries carried
    today are kept, so re-running save in the same day is idempotent
    instead of wiping the pool. Without graduation the pool grows
    monotonically (~+50-100/week, reached ~500 papers) and the report
    re-lists the same papers forever.

    Abstracts are stored in the pool (looked up from the same-date
    candidates file) so next week's merge does not need a backfill pass.
    """
    if min_relevance is None:
        cfg = load_config()
        min_relevance = cfg.get("carryover", {}).get("min_relevance", 4)

    with open(scored_file, "r", encoding="utf-8") as f:
        scored = json.load(f)

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    prev = {}  # base id -> carried_from of the existing pool
    if os.path.exists(CARRYOVER_FILE):
        try:
            with open(CARRYOVER_FILE, "r", encoding="utf-8") as f:
                for p in json.load(f):
                    prev[base_id(p.get("id"))] = p.get("carried_from", "")
        except (json.JSONDecodeError, KeyError, TypeError):
            prev = {}

    # Abstracts live in the candidates file for the same date
    abstracts = {}
    cand_file = os.path.basename(scored_file).replace("scored_", "candidates_")
    cand_file = os.path.join(os.path.dirname(scored_file) or OUTPUT_DIR, cand_file)
    if os.path.exists(cand_file):
        try:
            with open(cand_file, "r", encoding="utf-8") as f:
                for p in json.load(f):
                    if p.get("abstract"):
                        abstracts[base_id(p.get("id"))] = p["abstract"]
        except (json.JSONDecodeError, KeyError, TypeError):
            abstracts = {}

    carry = []
    graduated = 0
    for p in scored.get("papers", []):
        if p.get("relevance", 0) < min_relevance:
            continue
        b = base_id(p["id"])
        if b in prev and prev[b] != today:
            graduated += 1  # carried on an earlier day -> graduates now
            continue
        carry.append({
            "id": p["id"],
            "title": p["title"],
            "abstract": abstracts.get(b, ""),
            "relevance": p["relevance"],
            "quality": p.get("quality", 0),
            "combined": p.get("combined", 0),
            "directions": p.get("directions", []),
            "carried_from": today,
        })

    with open(CARRYOVER_FILE, "w", encoding="utf-8") as f:
        json.dump(carry, f, ensure_ascii=False, indent=2)

    with_abs = sum(1 for p in carry if p["abstract"])
    print(f"Saved {len(carry)} papers to carryover (relevance >= {min_relevance}, "
          f"{with_abs} with stored abstracts); graduated {graduated} already-carried papers")
    return carry


def merge_carryover(candidates_file):
    """Merge carryover papers into current candidate pool."""
    if not os.path.exists(CARRYOVER_FILE):
        print("No carryover file found. Skipping merge.")
        return 0

    with open(CARRYOVER_FILE, "r", encoding="utf-8") as f:
        carry = json.load(f)

    if not carry:
        print("Carryover is empty. Skipping merge.")
        return 0

    with open(candidates_file, "r", encoding="utf-8") as f:
        candidates = json.load(f)

    # Get existing IDs to avoid duplicates (version-insensitive: a paper
    # re-fetched as v2 must not duplicate its v1 carryover entry)
    existing_ids = {base_id(p["id"]) for p in candidates}
    merged_count = 0

    for p in carry:
        if base_id(p["id"]) not in existing_ids:
            # Re-add as candidate with a carryover flag
            candidates.append({
                "id": p["id"],
                "title": p["title"],
                "abstract": p.get("abstract", ""),  # stored at save time; backfill only if empty
                "authors": [],
                "primary_category": "",
                "categories": [],
                "published": "",
                "pdf_url": "",
                "abs_url": "",
                "retrieval_score": 0.99,  # High score to ensure inclusion
                "carryover": True,
                "carried_from": p.get("carried_from", ""),
                "prev_relevance": p.get("relevance", 0),
                "prev_quality": p.get("quality", 0),
            })
            existing_ids.add(base_id(p["id"]))
            merged_count += 1

    with open(candidates_file, "w", encoding="utf-8") as f:
        json.dump(candidates, f, ensure_ascii=False, indent=2)

    print(f"Merged {merged_count} carryover papers (skipped {len(carry) - merged_count} duplicates)")
    return merged_count


def main():
    parser = argparse.ArgumentParser(description="Carryover management")
    parser.add_argument("action", choices=["save", "merge"], help="save or merge")
    parser.add_argument("--scored", type=str, help="Scored JSON file (for save)")
    parser.add_argument("--candidates", type=str, help="Candidates JSON file (for merge)")
    parser.add_argument("--min-relevance", type=int, default=None,
                        help="Min relevance for carryover (default: config.yaml carryover.min_relevance, else 4)")
    args = parser.parse_args()

    if args.action == "save":
        if not args.scored:
            date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            args.scored = os.path.join(OUTPUT_DIR, f"scored_{date_str}.json")
        save_carryover(args.scored, args.min_relevance)
    elif args.action == "merge":
        if not args.candidates:
            date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            args.candidates = os.path.join(OUTPUT_DIR, f"candidates_{date_str}.json")
        merge_carryover(args.candidates)


if __name__ == "__main__":
    main()
