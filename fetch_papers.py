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
import re
import sys
import time
import argparse
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import requests
import yaml

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(SCRIPT_DIR, "config.yaml")
OUTPUT_DIR = os.path.join(SCRIPT_DIR, "output")

# 2026-08-11: the export.arxiv.org search API started WAF-blocking queries
# with programmatic signatures (sortBy/id_list params, submittedDate ranges)
# from this cluster's egress IPs — "Rate exceeded." / silent tarpit. OAI-PMH
# is arXiv's sanctioned bulk-harvesting interface on a separate host and is
# unaffected, so it is now the primary fetch path; the arxiv-lib search path
# remains as fallback. See memory/incident_arxiv_export_blocked_2026-08-11.md
OAI_BASE = "https://oaipmh.arxiv.org/oai"
OAI_NS = {"oai": "http://www.openarchives.org/OAI/2.0/",
          "ax": "http://arxiv.org/OAI/arXiv/"}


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


def _collapse(text):
    return re.sub(r"\s+", " ", text or "").strip()


def fetch_papers_oai(categories, keywords, days, max_papers, end_date=None):
    """Bulk-harvest recent cs.* papers via OAI-PMH and filter locally.

    Only innocuous parameters go over the wire (verb/metadataPrefix/set/
    from/until, then resumptionToken) — no sortBy/id_list/submittedDate
    query syntax, which the search-API WAF flags. Date window, category
    and keyword filtering all happen client-side.
    """
    if end_date is None:
        end_date = datetime.now(timezone.utc)
    start_date = end_date - timedelta(days=days)

    print(f"[OAI] Harvesting set=cs from {start_date:%Y-%m-%d} to {end_date:%Y-%m-%d}")
    print(f"[OAI] Categories filter: {', '.join(categories)}")

    wanted = set(categories)
    session = requests.Session()
    session.headers["User-Agent"] = "paper-radar/1.0 (academic weekly digest)"

    params = {
        "verb": "ListRecords",
        "metadataPrefix": "arXiv",
        "set": "cs",
        "from": start_date.strftime("%Y-%m-%d"),
        "until": end_date.strftime("%Y-%m-%d"),
    }

    unique_papers = {}
    scanned = 0
    page = 0
    token_retry_unquoted = False

    while True:
        page += 1
        try:
            r = session.get(OAI_BASE, params=params, timeout=120)
        except requests.RequestException as e:
            print(f"[OAI] page {page} request failed: {e}", flush=True)
            time.sleep(10)
            r = session.get(OAI_BASE, params=params, timeout=120)

        if r.status_code == 503:  # OAI flow control
            wait = int(r.headers.get("Retry-After", "15"))
            print(f"[OAI] 503 flow control, waiting {wait}s", flush=True)
            time.sleep(min(wait, 120))
            page -= 1
            continue
        r.raise_for_status()

        root = ET.fromstring(r.content)
        err = root.find("oai:error", OAI_NS)
        if err is not None:
            code = err.get("code", "")
            if code == "badResumptionToken" and not token_retry_unquoted and "resumptionToken" in params:
                # token opacity workaround: some server builds want it decoded
                params["resumptionToken"] = urllib.parse.unquote(params["resumptionToken"])
                token_retry_unquoted = True
                page -= 1
                continue
            if code == "noRecordsMatch":
                break
            raise RuntimeError(f"OAI error {code}: {_collapse(err.text)}")

        for rec in root.iter(f"{{{OAI_NS['oai']}}}record"):
            meta = rec.find(f".//{{{OAI_NS['ax']}}}arXiv")
            if meta is None:
                continue
            scanned += 1
            pid = _collapse(meta.findtext(f"{{{OAI_NS['ax']}}}id"))
            created = _collapse(meta.findtext(f"{{{OAI_NS['ax']}}}created"))
            cats = _collapse(meta.findtext(f"{{{OAI_NS['ax']}}}categories")).split()

            # window filter on submission date (OAI from/until match the
            # datestamp, which also catches updates of older papers)
            if created and not (start_date.strftime("%Y-%m-%d") <= created <= end_date.strftime("%Y-%m-%d")):
                continue
            if wanted and not (set(cats) & wanted):
                continue
            if pid in unique_papers:
                continue

            title = _collapse(meta.findtext(f"{{{OAI_NS['ax']}}}title"))
            abstract = _collapse(meta.findtext(f"{{{OAI_NS['ax']}}}abstract"))
            if keywords and not matches_keywords(f"{title} {abstract}", keywords):
                continue

            authors = []
            for a in meta.findall(f".//{{{OAI_NS['ax']}}}author")[:10]:
                fore = _collapse(a.findtext(f"{{{OAI_NS['ax']}}}forenames"))
                key = _collapse(a.findtext(f"{{{OAI_NS['ax']}}}keyname"))
                authors.append(_collapse(f"{fore} {key}"))

            unique_papers[pid] = {
                "id": pid,
                "title": title,
                "abstract": abstract,
                "authors": authors,
                "primary_category": cats[0] if cats else "",
                "categories": cats,
                "published": created,
                "pdf_url": f"http://arxiv.org/pdf/{pid}",
                "abs_url": f"http://arxiv.org/abs/{pid}",
            }

        token_el = root.find(f".//{{{OAI_NS['oai']}}}resumptionToken")
        token = _collapse(token_el.text if token_el is not None else "")
        print(f"[OAI] page {page}: scanned {scanned}, kept {len(unique_papers)}", flush=True)

        if not token or len(unique_papers) >= max_papers:
            break
        params = {"verb": "ListRecords", "resumptionToken": token}
        time.sleep(4)  # politeness between pages

    papers = list(unique_papers.values())[:max_papers]
    papers.sort(key=lambda p: p.get("published", ""), reverse=True)
    print(f"[OAI] Total unique papers after filtering: {len(papers)}")
    return papers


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

    # OAI-PMH first (immune to the search-API WAF), legacy search API as fallback
    try:
        papers = fetch_papers_oai(categories, keywords, days, max_papers, end_date=end_date)
    except Exception as e:
        print(f"[OAI] harvesting failed ({e}); falling back to search API", flush=True)
        papers = []
    if not papers:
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
