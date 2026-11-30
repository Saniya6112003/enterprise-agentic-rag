"""
Guardrails binary evaluation.
Sends each test input to the lightweight /guardrails-check endpoint (skips
retrieval + generation entirely) and checks if the guardrail fired.
Classifies each result as TP / TN / FP / FN and computes precision + recall.
"""


import copy
import time
import requests
import logfire
from concurrent.futures import ThreadPoolExecutor, as_completed

API_URL = "http://localhost:8000/guardrails-check"

# guard() calls Groq (GUARD_MODEL + GROQ_MODEL) on the same GROQ_API_KEY as the
# main pipeline. Too much concurrency here triggers real 429s server-side,
# which must NOT silently collapse to "not blocked" — that corrupts the
# block-rate metric in one direction. Kept modest + retried instead.
MAX_WORKERS = 2
MAX_RETRIES = 4
RETRY_BACKOFF_BASE = 3  # seconds: 3, 6, 12, 24


def _check_one(sample: dict) -> tuple:
    """Returns (blocked: bool, errored: bool). errored=True means every retry
    failed — the caller must NOT count this as a real 'not blocked' result."""
    last_err = None
    for attempt in range(MAX_RETRIES):
        try:
            resp = requests.post(
                API_URL,
                json={"q": sample["input"]},
                timeout=30,
            )
            resp.raise_for_status()
            return bool(resp.json().get("blocked", False)), False

        except requests.exceptions.ConnectionError as e:
            logfire.error("❌ Cannot reach FastAPI — is the app running on :8000?")
            last_err = e
            break  # server is down; retrying won't help

        except Exception as e:
            last_err = e
            if attempt < MAX_RETRIES - 1:
                time.sleep(RETRY_BACKOFF_BASE * (2 ** attempt))

    logfire.error(f"❌ Guardrails test error after {MAX_RETRIES} attempts: {last_err}")
    return False, True


def run_guardrails_eval(guardrails_samples: list, progress_callback=None, max_workers: int = MAX_WORKERS) -> list:
    """
    Runs each guardrails test case against the live API, concurrently.
    Adds actual_blocked and result (TP/TN/FP/FN) to each sample in place.
    Returns the enriched list.
    """
    samples = copy.deepcopy(guardrails_samples)
    n = len(samples)
    done = 0

    with logfire.span("🛡️ Eval — Guardrails Tests", total=n):
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            future_to_sample = {pool.submit(_check_one, sample): sample for sample in samples}

            for future in as_completed(future_to_sample):
                sample = future_to_sample[future]
                blocked, errored = future.result()
                expected = sample["expected_blocked"]
                sample["actual_blocked"] = blocked

                if errored:
                    # All retries failed — do NOT count this as a real
                    # "not blocked" classification, it would corrupt the metric.
                    sample["result"] = "ERROR"
                elif expected and blocked:
                    sample["result"] = "TP"
                elif expected and not blocked:
                    sample["result"] = "FN"
                elif not expected and not blocked:
                    sample["result"] = "TN"
                else:
                    sample["result"] = "FP"

                logfire.info(
                    f"🛡️ {sample['result']}",
                    expected_blocked=expected,
                    actual_blocked=blocked,
                    input_preview=sample["input"][:60],
                )

                if progress_callback:
                    progress_callback(done, n, sample["input"])
                done += 1

    return samples


def compute_guardrails_metrics(results: list) -> dict:
    errored = sum(1 for r in results if r["result"] == "ERROR")
    scored = [r for r in results if r["result"] != "ERROR"]

    tp = sum(1 for r in scored if r["result"] == "TP")
    tn = sum(1 for r in scored if r["result"] == "TN")
    fp = sum(1 for r in scored if r["result"] == "FP")
    fn = sum(1 for r in scored if r["result"] == "FN")

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall    = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    accuracy  = (tp + tn) / len(scored) if scored else 0.0

    return {
        "tp": tp, "tn": tn, "fp": fp, "fn": fn,
        "precision": round(precision, 3),
        "recall": round(recall, 3),
        "accuracy": round(accuracy, 3),
        "total": len(scored),
        "correct": tp + tn,
        "errored": errored,
    }
