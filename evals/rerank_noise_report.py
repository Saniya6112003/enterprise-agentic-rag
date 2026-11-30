"""
Pre- vs post-rerank retrieval precision on the 15-sample golden dataset.

Uses the source_type label stored on every Qdrant point at ingestion time
(DATA/true_data -> "true", DATA/noisy_data -> "noisy") and each golden sample's
domain (which names its source document) to measure, per query:

  - True-data precision: fraction of kept chunks that come from true_data
  - Source-document precision: fraction of kept chunks from the exact document
    the golden answer was written from

for three context sets: the raw top-15 from Qdrant, the top-5 by vector score
alone (a no-reranker baseline), and the top-5 after FlashRank reranking.

Only Gemini (query embedding) and the local FlashRank model are called — no Groq,
so this is cheap to run and doesn't need the FastAPI server.

Usage:
    python -m evals.rerank_noise_report
"""

import sys

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

import json
from datetime import datetime
from pathlib import Path

import logfire

logfire.configure(send_to_logfire=False)

from app.services.retrieval.qdrant_service import search_enterprise_knowledge
from app.services.retrieval.ranking_service import rerank_with_scores

GOLDEN_PATH = Path(__file__).parent / "golden_dataset.json"
OUT_PATH = Path(__file__).parent / "rerank_noise_results.json"
CANDIDATES = 15
KEEP = 5


def _precision(chunks: list[dict], predicate) -> float:
    return sum(1 for c in chunks if predicate(c)) / len(chunks) if chunks else 0.0


def main():
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    samples = golden["rag_samples"]

    rows = []
    for i, sample in enumerate(samples, 1):
        question, domain = sample["question"], sample["domain"]
        candidates = search_enterprise_knowledge(question, limit=CANDIDATES)
        if not candidates:
            raise SystemExit("Qdrant returned no results — is the cluster up and the collection ingested?")

        vector_top = candidates[:KEEP]
        ranked = rerank_with_scores(question, [c["content"] for c in candidates], top_n=KEEP)
        rerank_top = [candidates[idx] for idx, _ in ranked]

        is_true = lambda c: c["source_type"] == "true"
        is_source_doc = lambda c: c["source"].startswith(domain)

        row = {
            "id": sample["id"],
            "question": question,
            "domain": domain,
            "true_precision": {
                "top15_vector": _precision(candidates, is_true),
                "top5_vector": _precision(vector_top, is_true),
                "top5_rerank": _precision(rerank_top, is_true),
            },
            "source_doc_precision": {
                "top15_vector": _precision(candidates, is_source_doc),
                "top5_vector": _precision(vector_top, is_source_doc),
                "top5_rerank": _precision(rerank_top, is_source_doc),
            },
            "rerank_top_sources": [f"{c['source']} ({c['source_type']})" for c in rerank_top],
        }
        rows.append(row)
        print(
            f"[{i:>2}/{len(samples)}] true: {row['true_precision']['top15_vector']:.2f} → "
            f"{row['true_precision']['top5_vector']:.2f} → {row['true_precision']['top5_rerank']:.2f} | "
            f"source-doc: {row['source_doc_precision']['top5_vector']:.2f} → "
            f"{row['source_doc_precision']['top5_rerank']:.2f} | {question[:55]}"
        )

    def mean(metric: str, stage: str) -> float:
        return round(sum(r[metric][stage] for r in rows) / len(rows), 3)

    stages = [("top15_vector", "Top-15 (vector only)"),
              ("top5_vector", "Top-5 (vector only, no rerank)"),
              ("top5_rerank", "Top-5 (after FlashRank rerank)")]

    print("\n=== Retrieval precision before vs after reranking (n=%d queries) ===" % len(rows))
    print(f"{'Context set':<34} {'True-data precision':<22} {'Source-doc precision'}")
    summary = {}
    for stage, label in stages:
        t, s = mean("true_precision", stage), mean("source_doc_precision", stage)
        summary[stage] = {"true_data_precision": t, "source_doc_precision": s}
        print(f"{label:<34} {t:<22.3f} {s:.3f}")

    OUT_PATH.write_text(json.dumps({
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "n_queries": len(rows),
        "summary": summary,
        "per_query": rows,
    }, indent=2), encoding="utf-8")
    print(f"\nSaved per-query results to {OUT_PATH}")


if __name__ == "__main__":
    main()
