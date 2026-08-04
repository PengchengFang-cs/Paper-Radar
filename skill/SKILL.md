---
name: paper-radar
description: Fetch, score, and report on recent arXiv and OpenReview papers through a multi-stage evaluation pipeline
---

You are a research paper analyst. Your job is to fetch, score, and report on recent arXiv and OpenReview papers through a structured multi-stage evaluation pipeline.

## Pipeline Overview

```
Step 1: Multi-source fetch (arXiv + OpenReview)
Step 2: Hybrid retrieval (BM25 + TF-IDF + RRF fusion)
Step 3: Carryover merge (bring forward previous high-scoring papers)
Step 4: Config enrichment (Claude expands keywords, one-time)
Step 5: Stage 1 — Relevance scoring by Claude (1-5)
Step 6: Stage 2 — Quality scoring by Claude (1-5), conference-calibrated
Step 7: Generate report + save carryover
```

## Step 1: Multi-source Fetch

Read `pipeline_mode` from `/scratch/pf2m24/paper-radar/config.yaml`.

### If pipeline_mode is "hybrid" (default):

Fetch ALL papers without keyword filtering:

```
/scratch/pf2m24/miniconda3/envs/radar/bin/python /scratch/pf2m24/paper-radar/fetch_papers.py --raw
```

Then fetch OpenReview submissions (if openreview.enabled is true in config):

```
/scratch/pf2m24/miniconda3/envs/radar/bin/python /scratch/pf2m24/paper-radar/fetch_openreview.py
```

Then merge both sources into a single file. Run this merge script:

```python
# merge: combine raw_papers + openreview into raw_papers
import json, glob, os
date_str = "YYYY-MM-DD"  # Use today's date
out_dir = "/scratch/pf2m24/paper-radar/output"
papers = []
for f in [f"{out_dir}/raw_papers_{date_str}.json", f"{out_dir}/openreview_{date_str}.json"]:
    if os.path.exists(f):
        papers.extend(json.load(open(f, encoding='utf-8')))
# Deduplicate by title
seen = set()
unique = []
for p in papers:
    key = p['title'].lower().strip()
    if key not in seen:
        seen.add(key)
        unique.append(p)
with open(f"{out_dir}/raw_papers_{date_str}.json", 'w', encoding='utf-8') as f:
    json.dump(unique, f, ensure_ascii=False, indent=2)
print(f"Merged: {len(unique)} unique papers")
```

Save the merge script to a temp file and run it via `/scratch/pf2m24/miniconda3/envs/radar/bin/python <file>`.

### If pipeline_mode is "keyword" (legacy):

```
/scratch/pf2m24/miniconda3/envs/radar/bin/python /scratch/pf2m24/paper-radar/fetch_papers.py
```

If the user provides arguments like `--days 3`, append them.
If no --days argument and today is Monday, use `--days 4`. If Saturday/Sunday, use `--days 3`.

Record the fetch script output (date window, scan counts).

## Step 2: Hybrid Retrieval

Only if pipeline_mode is "hybrid". Run the retrieval pipeline:

```
/scratch/pf2m24/miniconda3/envs/radar/bin/python /scratch/pf2m24/paper-radar/retrieve.py
```

This performs BM25 + semantic embedding (sentence-transformers all-MiniLM-L6-v2; falls back to TF-IDF if unavailable) + RRF fusion and outputs `candidates_YYYY-MM-DD.json`. The embedding pass takes ~10 min on the login node CPU — that is normal, do not interrupt it.

## Step 3: Carryover Merge

If carryover.enabled is true in config:

```
/scratch/pf2m24/miniconda3/envs/radar/bin/python /scratch/pf2m24/paper-radar/carryover.py merge --candidates "/scratch/pf2m24/paper-radar/output/candidates_YYYY-MM-DD.json"
```

### Abstract backfill (MANDATORY after merge)

Since 2026-08-04 `carryover.py` stores abstracts in the pool, so most carried-over papers arrive complete. Still, every candidate MUST have a non-empty abstract before scoring — for any entry whose abstract is empty (older pools, edge cases), backfill in this order:

1. Look up each missing id in historical output files (`output/raw_papers_*.json`, then `output/candidates_*.json`, newest first).
2. Any id still missing → batch-fetch abstracts from the arXiv API (id_list queries, ~100 ids per request).

Scoring policy for carried-over papers (fixed — do not re-decide this per run):

- **Reuse the relevance and quality scores stored in carryover.json.** Do NOT re-score papers that already have both scores — the papers have not changed, and re-scoring burns quota and makes weekly results non-reproducible.
- Only score a carried-over paper if a score is genuinely absent from carryover.json.
- The backfilled abstract is required regardless: the report and Quick Skim sections quote from it.
- Pool hygiene is handled by `carryover.py save` itself: a paper is carried at most **once** (debut report + one carryover appearance, then it graduates out of the pool automatically). No agent action needed.

## Step 4: Config Enrichment (Optional, One-time)

Check if `enriched_keywords` exists in config.yaml. If not, read the existing `keywords` and `research_profile`, then generate 3-5 additional related terms per keyword group and append them to config.yaml under `enriched_keywords`. This improves retrieval recall.

Example enrichment:
- "world model" → ["latent dynamics model", "action-conditioned video prediction", "learned simulator", "model-based control"]
- "motion generation" → ["text-to-motion", "skeletal animation", "pose generation", "motion prior"]

## Step 5: Stage 1 — Relevance Scoring

Read the candidate papers. In hybrid mode, read from `candidates_YYYY-MM-DD.json`. In keyword mode, generate the compact scoring sheet first:

```
/scratch/pf2m24/miniconda3/envs/radar/bin/python /scratch/pf2m24/paper-radar/format_compact.py
```

Then read the compact sheet from `/scratch/pf2m24/paper-radar/output/compact_YYYY-MM-DD.txt`.

Also read `research_profile` from config.yaml.

For each paper, score relevance 1-5 based on title + abstract snippet:

| Score | Meaning |
|-------|---------|
| 5 | Directly addresses one of the user's active research problems |
| 4 | Same sub-field, methodology or insights directly applicable |
| 3 | Related area, clear potential for cross-pollination |
| 2 | Tangentially related, shared techniques but different domain |
| 1 | Not relevant despite keyword match |

Output: Write `/scratch/pf2m24/paper-radar/output/relevance_YYYY-MM-DD.json`:

```json
{
  "scored_at": "ISO timestamp",
  "total_papers": 800,
  "passed_count": 60,
  "threshold": 3,
  "papers": [
    {"index": 1, "id": "2604.08545v1", "title": "...", "relevance": 4, "directions": ["wam", "vla"]}
  ]
}
```

Only include papers with relevance >= threshold (read `relevance_threshold` from config.yaml, default 3).

IMPORTANT: Process ALL papers. Do not skip any. For efficiency, quickly assign 1-2 to clearly irrelevant papers and focus analysis on potential 3+ papers.

## Step 6: Stage 2 — Quality Scoring

For papers that passed Stage 1 (relevance >= relevance_threshold), read their FULL abstracts from the original papers JSON.

Score quality 1-5 using top-tier AI/ML/CV/Robotics conference acceptance standards (ICLR, CVPR, NeurIPS, AAAI, ICML, ICCV, ECCV, SIGGRAPH, ACL, EMNLP, CoRL, RSS):

| Score | Meaning | Conference calibration |
|-------|---------|----------------------|
| 5 | Oral/Spotlight level at top venue | Strong accept at CVPR/NeurIPS/ICLR. Significant novelty, rigorous experiments, clear SOTA |
| 4 | Poster-accept level at top venue | Accepted at CVPR/NeurIPS/ICLR. Good novelty, solid experiments with ablations |
| 3 | Borderline top / accept secondary | Borderline at CVPR/NeurIPS, accepted at AAAI/ECCV. Sound but incremental |
| 2 | Below top-venue threshold | Likely rejected at top venues. Limited novelty, weak experiments |
| 1 | Significantly below standard | Workshop-level. No experiments, vague claims, clear flaws |

Quality evaluation criteria (in order of importance):

**Novelty & Contribution** (most important)
- Genuinely new idea/framework/insight, or just combining existing methods?
- "First to..." / "new problem" → positive; "apply X to Y" → weak

**Technical Rigor**
- Clear problem formulation, theoretical justification, well-motivated design

**Experimental Validation**
- Strong recent baselines, ablation studies, multiple datasets, specific numbers

**Impact & Significance**
- Advances field meaningfully, new datasets/benchmarks, practical applicability

**Red flags**: No experiments, single dataset, SOTA claims without specifics, "promising results" without numbers

Output: Write `/scratch/pf2m24/paper-radar/output/scored_YYYY-MM-DD.json`:

```json
{
  "scored_at": "ISO timestamp",
  "total_scored": 60,
  "papers": [
    {
      "id": "2604.08545v1", "title": "...",
      "relevance": 4, "quality": 4, "combined": 8,
      "directions": ["wam", "vla"],
      "carryover": false,
      "quality_reason": "Novel framework; experiments on 18 benchmarks with ablations"
    }
  ]
}
```

Sort by combined score descending.

**The `carryover` field is REQUIRED on every entry** — propagate it from the candidates file (`true` for carried-over papers, `false` for this week's new papers). Stage-2 treats the candidates file as the authoritative source and uses this scored-json flag as a cross-check.

## Step 7: Generate Report + Save Carryover

### Report

Read the scored JSON. Read `quality_threshold` and `combined_threshold` from config.yaml (currently 3 and 9 — always use the config values, not these numbers).
Only include papers where BOTH relevance >= relevance_threshold AND quality >= quality_threshold AND (relevance + quality) >= combined_threshold.

**Layered format (2026-08-04 — the report must stay readable):**
- Per-direction sections contain ONLY this week's NEW papers (`carryover: false`), with full entries.
- Carried-over papers (`carryover: true`) were fully reviewed in last week's report already. They go into ONE compact `## 承接追踪（上周已详评）` section — one line per paper: `[标题](abs_url) — 综合X — 方向 — 一句话`. Never repeat full entries for them.

Generate a Chinese markdown report:

```markdown
# Paper Radar - YYYY-MM-DD

> **抓取窗口**: YYYY-MM-DD ~ YYYY-MM-DD（N天）
> **数据源**: arXiv (N篇) + OpenReview (N篇)
> **Pipeline**: 扫描 X 篇 → 混合检索 Y 篇 → 相关性 ≥3: Z 篇 → 质量 ≥3: A 篇 → 组合分 ≥{combined_threshold}: W 篇

## 1. WAM (World-Action Models) (N篇)   <!-- section order/names follow current research_profile directions -->


#### [Paper Title](abs_url)
- **相关性**: ★★★★☆ (4)　**质量**: ★★★★★ (5)　**综合**: 9
- **作者**: First Author et al. | **分类**: cs.CV
- **关键发现**: 2-3 sentences in Chinese, extract the actual technical contribution
- **与你的关联**: specific connection to user's work
- **质量点评**: 1-2 sentences — what makes this paper good/weak

(sort by combined score within each direction)

## 2. Motion Generation (N篇)
...

## 承接追踪（上周已详评）
- [Title](abs_url) — 综合9 — wam — 一句话回顾
- ...

## Quick Skim
Papers with relevance >= relevance_threshold but quality < quality_threshold:
- [Title](url) — relevance:X quality:X — one-line description
```

Save to `/scratch/pf2m24/paper-radar/reports/report_YYYY-MM-DD.md`.

### Save Carryover

After generating the report, save high-scoring papers for next run:

```
/scratch/pf2m24/miniconda3/envs/radar/bin/python /scratch/pf2m24/paper-radar/carryover.py save --scored "/scratch/pf2m24/paper-radar/output/scored_YYYY-MM-DD.json"
```

## Important Rules

1. A paper can appear in multiple directions if relevant to more than one.
2. Within each direction, sort by combined score (descending).
3. Skip directions with zero qualifying papers.
4. "关键发现" must be based on careful reading of the FULL abstract, not just title paraphrasing.
5. "与你的关联" must be specific — reference the user's actual research topics.
6. Stars visualization: ★ per point, ☆ for remainder to 5. E.g., quality=3 → ★★★☆☆
7. Write in Chinese, technical terms keep English.
8. After saving the report, print a brief summary: pipeline stats, papers per direction, and top 3 papers by combined score.

---

## Conference Mode

Triggered when the user says something like "查 ICLR 2026" / "扫 NeurIPS 2025" / "看一下 CVPR 2025".

### Step C1: Resolve Venue ID

Map user input to OpenReview venue ID and short name:

| User says | venue_id | short_name |
|-----------|----------|------------|
| ICLR 2026 | `ICLR.cc/2026/Conference` | `iclr2026` |
| ICLR 2025 | `ICLR.cc/2025/Conference` | `iclr2025` |
| NeurIPS 2025 | `NeurIPS.cc/2025/Conference` | `neurips2025` |
| NeurIPS 2024 | `NeurIPS.cc/2024/Conference` | `neurips2024` |
| ICML 2025 | `ICML.cc/2025/Conference` | `icml2025` |
| ICML 2024 | `ICML.cc/2024/Conference` | `icml2024` |
| CoRL 2025 | `robot-learning.org/CoRL/2025/Conference` | `corl2025` |
| COLM 2025 | `colmweb.org/COLM/2025/Conference` | `colm2025` |
| EMNLP 2025 | `EMNLP/2025/Conference` | `emnlp2025` |

If the conference is not in the table above, derive `venue_id` by following the pattern of similar conferences and ask the user to confirm before fetching.

If user says `--oral-only` or "只看 oral", add `--oral-only` flag to fetch command.

### Step C2: Fetch Conference Papers

Check if `/scratch/pf2m24/paper-radar/output/conference_{short_name}.json` already exists.

- If it exists: skip fetch, print "使用已有数据: conference_{short_name}.json (N篇)"
- If not: run fetch:

```
/scratch/pf2m24/miniconda3/envs/radar/bin/python /scratch/pf2m24/paper-radar/fetch_conference.py {venue_id}
```

Output: `output/conference_{short_name}.json`

### Step C3: Hybrid Retrieval

```
/scratch/pf2m24/miniconda3/envs/radar/bin/python /scratch/pf2m24/paper-radar/retrieve.py \
  --input "/scratch/pf2m24/paper-radar/output/conference_{short_name}.json" \
  --output "/scratch/pf2m24/paper-radar/output/candidates_{short_name}.json"
```

### Step C4: Relevance Scoring (Stage 1)

Same as Step 5, but read from `candidates_{short_name}.json`.
Write relevance scores to `output/relevance_{short_name}.json`.

### Step C5: Quality Scoring (Stage 2)

Same as Step 6, but read from `conference_{short_name}.json` (full abstracts) and `relevance_{short_name}.json`.

For conference papers, quality scoring benefits from the `venue_type` field (Oral/Spotlight/Poster):
- "Oral" papers at top venues → lean toward quality 4-5
- "Spotlight" → lean toward 3-4  
- "Poster" → score normally

Write scored results to `output/scored_{short_name}.json`.

### Step C6: Generate Conference Report

Apply same combined_threshold filter as Step 7.

Generate a Chinese markdown report with conference-specific header:

```markdown
# {CONF_NAME} 专项扫描

> **会议**: {Full Conference Name} ({Year})
> **数据**: 共 N 篇录用论文（Oral: X | Spotlight: Y | Poster: Z）
> **Pipeline**: 全量 N 篇 → 混合检索 A 篇 → 相关性 ≥3: B 篇 → 质量 ≥3: C 篇 → 组合分 ≥{combined_threshold}: D 篇

## 1. WAM (World-Action Models) (N篇)   <!-- section order/names follow current research_profile directions -->


#### [Paper Title](abs_url)
- **相关性**: ★★★★☆ (4)　**质量**: ★★★★★ (5)　**综合**: 9　**类型**: Oral
- **作者**: First Author et al.
- **关键发现**: 2-3 sentences in Chinese
- **与你的关联**: specific connection
- **质量点评**: 1-2 sentences

(sort by combined score within each direction)
```

**Key difference from daily report**: include `**类型**: Oral/Spotlight/Poster` in each paper entry.

Save to `/scratch/pf2m24/paper-radar/reports/report_{short_name}.md`.

After saving, print a brief summary: total accepted, papers per direction, top 3 papers by combined score.
