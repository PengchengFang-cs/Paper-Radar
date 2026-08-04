"""
Format fetched papers into a compact scoring sheet for Claude.
Outputs two files:
  - compact_YYYY-MM-DD.txt  : Title + short abstract (for relevance scanning)
  - full abstracts are in the original JSON (read on demand for quality scoring)
"""
import json
import os
import sys
from datetime import datetime, timezone

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_DIR = os.path.join(SCRIPT_DIR, "output")


def main():
    date_str = sys.argv[1] if len(sys.argv) > 1 else datetime.now(timezone.utc).strftime("%Y-%m-%d")
    input_file = os.path.join(OUTPUT_DIR, f"papers_{date_str}.json")

    if not os.path.exists(input_file):
        print(f"Error: {input_file} not found")
        sys.exit(1)

    with open(input_file, "r", encoding="utf-8") as f:
        papers = json.load(f)

    compact_file = os.path.join(OUTPUT_DIR, f"compact_{date_str}.txt")
    with open(compact_file, "w", encoding="utf-8") as f:
        f.write(f"# Paper Radar Scoring Sheet - {date_str}\n")
        f.write(f"# Total: {len(papers)} papers\n")
        f.write(f"# Format: [index] ID | Category | Title\n")
        f.write(f"#         Abstract snippet (first 150 chars)\n")
        f.write(f"#\n\n")

        for i, p in enumerate(papers, 1):
            abs_snippet = p["abstract"][:150].replace("\n", " ").strip()
            f.write(f"[{i}] {p['id']} | {p['primary_category']} | {p['title']}\n")
            f.write(f"    {abs_snippet}...\n\n")

    print(f"Compact scoring sheet: {compact_file}")
    print(f"Total papers: {len(papers)}")


if __name__ == "__main__":
    main()
