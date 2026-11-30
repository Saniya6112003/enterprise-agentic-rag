"""
Headless runner for Table IV — "Evaluation Results on the 15-Sample Golden Dataset".

Runs Phase 1 (live pipeline) then Phase 2 (RAGAS metrics)
against the running FastAPI app and prints the per-metric mean scores.
Each metric is saved to evals/eval_report_results.json as soon as it finishes
(merged with earlier runs), together with the judge model that scored it.

Prerequisites:
  1. uvicorn app.main:app --port 8000   (running in another terminal; not needed with --skip-pipeline)
  2. .env has GROQ_API_KEY / JUDGE_GROQ and the vector store settings
  3. Vector store already ingested (python -m app.ingestion.processor ...)

Usage:
    python -m evals.run_eval_report                       # Phase 1 + all 5 metrics
    python -m evals.run_eval_report --skip-pipeline       # re-score saved evals/enriched_dataset.json
    python -m evals.run_eval_report --skip-pipeline --only context_precision,context_recall
"""

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime

# Redirected/piped stdout on Windows defaults to cp1252, which can't encode
# the emoji used in status_cb prints throughout metrics.py/pipeline.py.
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv
load_dotenv()

import requests

from evals.pipeline import run_pipeline, load_golden_dataset, save_results
from evals.metrics import run_all_metrics, METRIC_SPECS, JUDGE_MODEL, JUDGE_REASONING_EFFORT

API_URL = "http://localhost:8000/"
ENRICHED_PATH = "evals/enriched_dataset.json"
REPORT_PATH = "evals/eval_report_results.json"
METRIC_LABELS = {key: label for key, label, *_ in METRIC_SPECS}


def _verdict(score: float) -> tuple[str, str]:
    """Score thresholds: >=0.75 Good/Ship, 0.50-0.74 Fair/Investigate, <0.50 Poor/Fix."""
    if score >= 0.75:
        return "Good", "Ship"
    if score >= 0.50:
        return "Fair", "Investigate before shipping"
    return "Poor", "Fix before shipping"


def _check_api_up():
    try:
        requests.get(API_URL, timeout=5).raise_for_status()
    except Exception:
        raise SystemExit(
            "Cannot reach FastAPI at http://localhost:8000 — "
            "start it first with: uvicorn app.main:app --port 8000"
        )


def _load_report(enriched: dict, fresh: bool) -> dict:
    """Existing report for the same Phase 1 data, or a new one when Phase 1 was re-run."""
    if not fresh and os.path.exists(REPORT_PATH):
        with open(REPORT_PATH, encoding="utf-8") as f:
            return json.load(f)
    samples = enriched["rag_samples"]
    tool_scores = []
    for sample in samples:
        # Tool Correctness: Jaccard overlap of expected vs actual tool sets (zero LLM calls).
        expected = set(sample.get("expected_tools") or [])
        actual = set(sample.get("actual_tools_called") or [])
        union = expected | actual
        tool_scores.append(len(expected & actual) / len(union) if union else 1.0)
    return {
        "phase1_generated_at": datetime.now().isoformat(timespec="seconds"),
        "samples_with_retrieved_context": sum(1 for s in samples if s.get("actual_contexts")),
        "tool_correctness": round(sum(tool_scores) / len(tool_scores), 3),
        "metrics": {},
    }


def _save_report(report: dict) -> None:
    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-pipeline", action="store_true",
                        help=f"reuse {ENRICHED_PATH} instead of re-querying the live API")
    parser.add_argument("--only", default="",
                        help="comma-separated metric keys: " + ",".join(METRIC_LABELS))
    args = parser.parse_args()
    only = [m.strip() for m in args.only.split(",") if m.strip()] or None

    if args.skip_pipeline:
        with open(ENRICHED_PATH, encoding="utf-8") as f:
            enriched = json.load(f)
        print(f"Loaded saved Phase 1 results from {ENRICHED_PATH}")
    else:
        _check_api_up()
        golden = load_golden_dataset()
        print(f"Loaded {len(golden['rag_samples'])} rag_samples from golden_dataset.json")
        print("\n=== Phase 1: Live Pipeline ===")
        enriched = run_pipeline(golden, progress_callback=lambda i, n, q, stage, r="": print(
            f"[{i+1}/{n}] {stage}: {q[:60]}"
        ))
        save_results(enriched, ENRICHED_PATH)

    report = _load_report(enriched, fresh=not args.skip_pipeline)
    _save_report(report)

    def on_metric_done(key, df):
        report["metrics"][key] = {
            "mean": round(float(df[key].mean()), 3),
            "judge_model": JUDGE_MODEL,
            "judge_reasoning_effort": JUDGE_REASONING_EFFORT,
            "scored_at": datetime.now().isoformat(timespec="seconds"),
            "per_sample": df.to_dict(orient="records"),
        }
        _save_report(report)

    print(f"\n=== Phase 2: RAGAS Metrics (judge: {JUDGE_MODEL}) ===")
    asyncio.run(run_all_metrics(enriched, status_cb=print, only=only, on_metric_done=on_metric_done))

    print("\n=== Table IV — Mean Scores ===")
    print(f"{'Metric':<24} {'Mean Score':<12} {'Verdict':<8} {'Judge'}")
    means = []
    for key, label in METRIC_LABELS.items():
        entry = report["metrics"].get(key)
        if not entry:
            print(f"{label:<24} {'—':<12} {'—':<8} not scored yet")
            continue
        means.append(entry["mean"])
        print(f"{label:<24} {entry['mean']:<12.3f} {_verdict(entry['mean'])[0]:<8} {entry['judge_model']}")

    tool = report["tool_correctness"]
    print(f"{'Tool Correctness':<24} {tool:<12.3f} {_verdict(tool)[0]:<8} (Jaccard, no LLM)")
    if len(means) == len(METRIC_LABELS):
        overall = round(sum(means) / len(means), 3)
        report["overall_mean_ragas"] = overall
        _save_report(report)
        print(f"{'Overall Mean (5 RAGAS)':<24} {overall:<12.3f} {_verdict(overall)[0]:<8}")

    print(f"\nSamples that actually retrieved context: {report['samples_with_retrieved_context']}"
          f"/{len(enriched['rag_samples'])}")
    print(f"Saved results to {REPORT_PATH}")


if __name__ == "__main__":
    main()
