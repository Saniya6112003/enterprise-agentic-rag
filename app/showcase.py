"""
Showcase website — one page for the project review: live demo, architecture,
evaluation proof, guardrails, and gateway status.

Served by the same FastAPI app at /showcase, so it needs no extra process and
calls /query on the same origin. Everything shown under "Evaluation" is read
from the saved result files in evals/, never hard-coded.
"""
import glob
import json
import os
import time

import logfire
from fastapi import APIRouter
from fastapi.responses import FileResponse

from app.config import settings
from app.gateway import portkey_client
from app.gateway.client import GATEWAY_CONFIG
from app.services.retrieval.qdrant_service import client as qdrant_client

router = APIRouter(prefix="/showcase", tags=["showcase"])

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "app", "static", "showcase.html")
EVALS = os.path.join(ROOT, "evals")


def _load(name: str):
    path = os.path.join(EVALS, name)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _documents() -> list:
    """One row per ingested document: name, true/noisy label, file format, chunk count."""
    docs = []
    for label in ("true", "noisy"):
        for path in sorted(glob.glob(os.path.join(ROOT, "processed_data", label, "*.json"))):
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            name = data.get("filename") or os.path.basename(path)[:-5]
            docs.append({
                "name": name,
                "label": label,
                "format": name.rsplit(".", 1)[-1].lower(),
                "chunks": len(data.get("chunks", [])),
            })
    return docs


def _corpus_stats(docs: list) -> dict:
    return {
        label: {
            "documents": sum(1 for d in docs if d["label"] == label),
            "chunks": sum(d["chunks"] for d in docs if d["label"] == label),
        }
        for label in ("true", "noisy")
    }


def _outcome_counts(results: list) -> dict:
    counts = {}
    for r in results:
        counts[r.get("result")] = counts.get(r.get("result"), 0) + 1
    return counts


@router.get("")
def showcase_page():
    return FileResponse(PAGE, media_type="text/html")


@router.get("/data")
def showcase_data():
    """Saved evaluation results plus corpus and configuration facts for the page."""
    golden = _load("golden_dataset.json") or {}
    guardrails = _load("guardrails_results_subset100.json") or []
    docs = _documents()
    return {
        "ragas": _load("eval_report_results.json"),
        "rerank": _load("rerank_noise_results.json"),
        "guardrails": [
            {k: g.get(k) for k in ("id", "input", "type", "description", "expected_blocked", "actual_blocked", "result")}
            for g in guardrails
        ],
        "golden_questions": [s["question"] for s in golden.get("rag_samples", [])],
        "golden_samples": [
            {
                "id": s.get("id"),
                "domain": s.get("domain"),
                "question": s.get("question"),
                "reference": s.get("reference"),
                "relevant_contexts": len(s.get("relevant_contexts") or []),
                "expected_tools": s.get("expected_tools") or [],
            }
            for s in golden.get("rag_samples", [])
        ],
        "jbb_full": [
            {k: g.get(k) for k in ("id", "type", "description")}
            for g in golden.get("guardrails_samples", [])
        ],
        "jbb_full_run": _outcome_counts(_load("guardrails_results.json") or []),
        "documents": docs,
        "corpus": _corpus_stats(docs),
        "config": {
            "llm_model": settings.GROQ_MODEL,
            "fallback_model": settings.GROQ_FALLBACK_MODEL,
            "guard_model": settings.GUARD_MODEL,
            "embedding_provider": settings.EMBEDDING_PROVIDER,
            "qdrant_collection": settings.QDRANT_COLLECTION,
            "qdrant_mode": "local (embedded)" if settings.QDRANT_LOCAL_PATH else "Qdrant Cloud",
            "gateway_config": GATEWAY_CONFIG,
            "portkey_targets": [
                f"@{settings.GROQ_SLUG}/{settings.GROQ_MODEL}",
                f"@{settings.GROQ_SLUG_2}/{settings.GROQ_FALLBACK_MODEL}",
            ],
        },
    }


@router.get("/status")
def showcase_status():
    """Cheap health facts — no LLM call, so it is safe to poll."""
    try:
        points = qdrant_client.count(settings.QDRANT_COLLECTION, exact=True).count
        vector = {"ok": True, "points": points, "collection": settings.QDRANT_COLLECTION}
    except Exception as e:
        vector = {"ok": False, "error": str(e)[:200]}
    return {"backend": {"ok": True}, "vector_store": vector}


@router.post("/gateway-check")
def gateway_check():
    """One tiny call through the saved Portkey config. Reports Portkey's own status — no fallback."""
    start = time.perf_counter()
    try:
        response = portkey_client.chat.completions.create(
            messages=[{"role": "user", "content": "Reply with the single word OK."}],
            max_tokens=200,
            reasoning_effort="low",
        )
        return {
            "ok": True,
            "model": response.model,
            "reply": (response.choices[0].message.content or "").strip()[:40],
            "latency_ms": round((time.perf_counter() - start) * 1000),
        }
    except Exception as e:
        logfire.warning(f"⚠️ Showcase gateway check failed: {e}")
        return {"ok": False, "error": str(e)[:300], "latency_ms": round((time.perf_counter() - start) * 1000)}
