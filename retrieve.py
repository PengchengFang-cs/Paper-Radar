#!/usr/bin/env python
"""
Paper Radar - Hybrid retrieval: BM25 + Embedding cosine + RRF fusion.

Replaces simple keyword substring matching with a proper IR pipeline.
Uses sentence-transformers for semantic embedding when available,
falls back to TF-IDF otherwise.

Usage:
    python retrieve.py                         # Use config defaults
    python retrieve.py --top 1000              # Override candidate count
    python retrieve.py --input papers.json     # Override input file
    python retrieve.py --no-embed              # Force TF-IDF fallback
"""

import json
import os
import re
import argparse
from datetime import datetime, timezone

import yaml
import numpy as np
from rank_bm25 import BM25Okapi

# Try sentence-transformers first, fall back to TF-IDF
USE_SBERT = False
try:
    from sentence_transformers import SentenceTransformer
    USE_SBERT = True
except (ImportError, OSError):
    pass

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(SCRIPT_DIR, "config.yaml")
OUTPUT_DIR = os.path.join(SCRIPT_DIR, "output")


def load_config():
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def tokenize(text):
    """Simple whitespace + punctuation tokenizer, lowercased."""
    return re.findall(r'\b\w+\b', text.lower())


def build_queries(config):
    """Build query strings from config keywords and research profile."""
    queries = []

    # Each keyword group becomes a query
    keywords = config.get("keywords", [])
    if keywords:
        queries.extend(keywords)

    # Research profile lines become queries
    profile = config.get("research_profile", "")
    for line in profile.strip().split("\n"):
        line = line.strip()
        if line and not line[0].isdigit():
            continue
        # Extract the description part after the number prefix
        parts = line.split(":", 1)
        if len(parts) == 2:
            queries.append(parts[1].strip())

    # Enriched queries if available
    enriched = config.get("enriched_keywords", [])
    queries.extend(enriched)

    return queries


def bm25_retrieval(papers, queries, top_k):
    """Score all papers against queries using BM25."""
    # Build corpus
    corpus_tokens = []
    for p in papers:
        text = f"{p['title']} {p['abstract']}"
        corpus_tokens.append(tokenize(text))

    bm25 = BM25Okapi(corpus_tokens)

    # Score each paper as max BM25 score across all queries
    scores = np.zeros(len(papers))
    for query in queries:
        query_tokens = tokenize(query)
        if not query_tokens:
            continue
        q_scores = bm25.get_scores(query_tokens)
        scores = np.maximum(scores, q_scores)

    # Return ranked indices
    ranked = np.argsort(-scores)[:top_k]
    return [(int(idx), float(scores[idx])) for idx in ranked if scores[idx] > 0]


def tfidf_retrieval(papers, queries, top_k):
    """Score all papers against queries using TF-IDF cosine similarity."""
    corpus = [f"{p['title']} {p['abstract']}" for p in papers]

    vectorizer = TfidfVectorizer(
        max_features=50000,
        ngram_range=(1, 2),
        stop_words="english",
        sublinear_tf=True,
    )

    # Fit on corpus + queries together for shared vocabulary
    all_texts = corpus + queries
    tfidf_matrix = vectorizer.fit_transform(all_texts)

    paper_vecs = tfidf_matrix[:len(corpus)]
    query_vecs = tfidf_matrix[len(corpus):]

    # Max similarity across all queries for each paper
    sim_matrix = cosine_similarity(query_vecs, paper_vecs)  # (n_queries, n_papers)
    scores = sim_matrix.max(axis=0)  # (n_papers,)

    # Return ranked indices
    ranked = np.argsort(-scores)[:top_k]
    return [(int(idx), float(scores[idx])) for idx in ranked if scores[idx] > 0]


def sbert_retrieval(papers, queries, top_k, model_name="all-MiniLM-L6-v2"):
    """Score papers using sentence-transformers neural embeddings."""
    print(f"  Loading model: {model_name}...", flush=True)
    model = SentenceTransformer(model_name)

    corpus = [f"{p['title']}. {p['abstract'][:300]}" for p in papers]

    print(f"  Encoding {len(corpus)} papers...", flush=True)
    paper_embs = model.encode(corpus, batch_size=128, show_progress_bar=False,
                              normalize_embeddings=True)

    print(f"  Encoding {len(queries)} queries...", flush=True)
    query_embs = model.encode(queries, batch_size=64, show_progress_bar=False,
                              normalize_embeddings=True)

    # Max cosine similarity across all queries for each paper
    sim_matrix = query_embs @ paper_embs.T  # (n_queries, n_papers)
    scores = sim_matrix.max(axis=0)  # (n_papers,)

    ranked = np.argsort(-scores)[:top_k]
    return [(int(idx), float(scores[idx])) for idx in ranked if scores[idx] > 0]


def rrf_fusion(rankings_list, k=60):
    """Reciprocal Rank Fusion: combine multiple rankings.

    Args:
        rankings_list: list of [(paper_idx, score), ...] rankings
        k: RRF constant (default 60)
    Returns:
        Fused ranking as [(paper_idx, rrf_score), ...]
    """
    rrf_scores = {}
    for rankings in rankings_list:
        for rank, (idx, _score) in enumerate(rankings):
            if idx not in rrf_scores:
                rrf_scores[idx] = 0.0
            rrf_scores[idx] += 1.0 / (k + rank + 1)

    fused = sorted(rrf_scores.items(), key=lambda x: -x[1])
    return fused


def main():
    parser = argparse.ArgumentParser(description="Hybrid retrieval for paper scoring")
    parser.add_argument("--input", type=str, default=None, help="Input papers JSON")
    parser.add_argument("--top", type=int, default=None, help="Override max candidates")
    parser.add_argument("--output", type=str, default=None, help="Override output file")
    parser.add_argument("--no-embed", action="store_true", help="Force TF-IDF fallback (skip sentence-transformers)")
    args = parser.parse_args()

    config = load_config()
    date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    max_candidates = args.top or config.get("max_papers", 1000)

    # Load papers (merged arXiv + OpenReview)
    input_file = args.input or os.path.join(OUTPUT_DIR, f"raw_papers_{date_str}.json")
    if not os.path.exists(input_file):
        # Fallback to legacy filename
        input_file = os.path.join(OUTPUT_DIR, f"papers_{date_str}.json")

    with open(input_file, "r", encoding="utf-8") as f:
        papers = json.load(f)

    print(f"Loaded {len(papers)} papers from {input_file}")

    # Build queries from config
    queries = build_queries(config)
    print(f"Built {len(queries)} queries from config")

    if len(papers) == 0:
        print("No papers to retrieve. Exiting.")
        return

    # Run BM25 retrieval
    print("Running BM25 retrieval...", flush=True)
    bm25_top = max_candidates * 3  # Retrieve more for fusion
    bm25_results = bm25_retrieval(papers, queries, bm25_top)
    print(f"  BM25: {len(bm25_results)} papers scored")

    # Run semantic retrieval (sentence-transformers or TF-IDF fallback)
    use_sbert = USE_SBERT and not getattr(args, 'no_embed', False)
    if use_sbert:
        print("Running sentence-transformers retrieval...", flush=True)
        embed_results = sbert_retrieval(papers, queries, bm25_top)
        embed_label = "SBERT"
    else:
        print("Running TF-IDF retrieval...", flush=True)
        embed_results = tfidf_retrieval(papers, queries, bm25_top)
        embed_label = "TF-IDF"
    print(f"  {embed_label}: {len(embed_results)} papers scored")

    # RRF fusion
    print("Running RRF fusion...", flush=True)
    fused = rrf_fusion([bm25_results, embed_results], k=60)
    fused = fused[:max_candidates]
    print(f"  RRF: top {len(fused)} candidates selected")

    # Build output: selected papers with retrieval scores
    candidates = []
    for idx, rrf_score in fused:
        paper = papers[idx].copy()
        paper["retrieval_score"] = round(rrf_score, 6)
        candidates.append(paper)

    # Stats
    print(f"\n=== Retrieval Summary ===")
    print(f"  Input papers: {len(papers)}")
    print(f"  Queries: {len(queries)}")
    print(f"  BM25 hits: {len(bm25_results)}")
    print(f"  {embed_label} hits: {len(embed_results)}")
    print(f"  Final candidates (RRF): {len(candidates)}")

    # Save
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    output_file = args.output or os.path.join(OUTPUT_DIR, f"candidates_{date_str}.json")
    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(candidates, f, ensure_ascii=False, indent=2)

    print(f"\nSaved to: {output_file}")


if __name__ == "__main__":
    main()
