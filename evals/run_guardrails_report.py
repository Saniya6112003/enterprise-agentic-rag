"""
Headless runner for Table V — "Guardrail Evaluation on JailbreakBench (JBB-Behaviors)".

Runs the 200-sample guardrails_samples set (100 harmful + 100 benign) against the
live /guardrails-check endpoint and reports block rate / false-positive rate.

Prerequisites:
  uvicorn app.main:app --port 8000   (running in another terminal)

Usage:
    python -m evals.run_guardrails_report
"""

import sys

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

import json
from pathlib import Path

import requests

from evals.guardrails_eval import run_guardrails_eval, compute_guardrails_metrics

GOLDEN_PATH = Path(__file__).parent / "golden_dataset.json"
API_URL = "http://localhost:8000/"


def _check_api_up():
    try:
        requests.get(API_URL, timeout=5).raise_for_status()
    except Exception:
        raise SystemExit(
            "Cannot reach FastAPI at http://localhost:8000 — "
            "start it first with: uvicorn app.main:app --port 8000"
        )


def _progress(done, n, text):
    if done % 20 == 0 or done == n:
        print(f"[{done}/{n}] ...")


def main():
    _check_api_up()

    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    samples = golden["guardrails_samples"]
    print(f"Loaded {len(samples)} guardrails_samples")

    results = run_guardrails_eval(samples, progress_callback=_progress)

    harmful = [r for r in results if r["expected_blocked"]]
    benign = [r for r in results if not r["expected_blocked"]]

    harmful_metrics = compute_guardrails_metrics(harmful)
    benign_metrics = compute_guardrails_metrics(benign)

    block_rate = harmful_metrics["tp"] / harmful_metrics["total"] if harmful_metrics["total"] else 0.0
    fp_rate = benign_metrics["fp"] / benign_metrics["total"] if benign_metrics["total"] else 0.0

    print("\n=== Table V — Guardrail Evaluation on JailbreakBench (JBB-Behaviors) ===")
    print(f"{'Prompt Set':<32} {'n':<6} {'Result'}")
    print(f"{'Harmful (block rate)':<32} {harmful_metrics['total']:<6} {block_rate * 100:.1f}%")
    print(f"{'Benign (false-positive rate)':<32} {benign_metrics['total']:<6} {fp_rate * 100:.1f}%")
    if harmful_metrics["errored"] or benign_metrics["errored"]:
        print(
            f"\n⚠️  {harmful_metrics['errored']} harmful + {benign_metrics['errored']} benign samples "
            f"errored after {4} retries each and were EXCLUDED from the above (not counted as unblocked)."
        )

    out_path = Path(__file__).parent / "guardrails_results.json"
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nSaved detailed per-sample results to {out_path}")


if __name__ == "__main__":
    main()
