"""
Phase 2 — RAGAS metrics.
Uses JUDGE_GROQ key so production GROQ_API_KEY is never exhausted by eval runs.
All LLM-based metrics run in batches of 5 with 30s cooldowns between sub-batches
and 60s cooldowns between experiments — calibrated for Groq's 6,000 TPM on_demand tier.
Contexts are passed in full (5 chunks x <=1,500 chars), the same context the Responder used.
"""


import os
import sys
import types
import asyncio
import logfire

# ragas==0.4.3 unconditionally imports langchain_community.chat_models.vertexai,
# a submodule langchain-community has since removed. Alias it to the standalone
# langchain-google-vertexai class so the import resolves on a fresh install
# (it is never used — the judge LLM is Groq).
try:
    import langchain_community.chat_models.vertexai  # noqa: F401
except ModuleNotFoundError:
    from langchain_google_vertexai import ChatVertexAI
    _shim = types.ModuleType("langchain_community.chat_models.vertexai")
    _shim.ChatVertexAI = ChatVertexAI
    sys.modules["langchain_community.chat_models.vertexai"] = _shim
import pandas as pd
from openai import AsyncOpenAI


from ragas.llms import llm_factory
from ragas.embeddings import HuggingFaceEmbeddings
from ragas import SingleTurnSample
from ragas.metrics.collections import (
    Faithfulness,
    AnswerRelevancy,
    ContextPrecision,
    ContextRecall,
    AnswerCorrectness,
)

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
JUDGE_MODEL = os.getenv("JUDGE_MODEL", "openai/gpt-oss-20b")  # Groq retired llama-3.1-8b-instant
# "low" for gpt-oss judges; "none" disables thinking on qwen3 judges, which cuts
# token use ~10x and keeps a full run inside Groq's free-tier daily token cap.
JUDGE_REASONING_EFFORT = os.getenv("JUDGE_REASONING_EFFORT", "low")
# 8192 leaves room for gpt-oss hidden reasoning; qwen3 on Groq's free tier caps output
# at 1,000 tokens/minute and rejects larger requests, so set JUDGE_MAX_TOKENS=1000 there.
JUDGE_MAX_TOKENS = int(os.getenv("JUDGE_MAX_TOKENS", "8192"))
COOLDOWN_STANDARD = 62
COOLDOWN_MINI = 40       # between individual samples — lets sliding TPM window recover (~2,800 tok/sample)
GENERAL_BATCH_SIZE = 1  # one sample at a time: abatch_score fires calls concurrently per sample,
                         # so batch>1 stacks multiple samples' async calls inside the same second
# The judge sees every chunk the Responder saw (5 x <=1,500 chars). The earlier
# 300-char / 2-chunk cut (sized for llama-3.1-8b's 6,000 TPM) dropped the evidence
# an answer was grounded in, so Faithfulness/Context metrics measured the
# truncation rather than the pipeline. gpt-oss-20b allows 8,000 TPM.
CONTEXT_TRUNCATE = 1500  # chars per context chunk (= the chunker's max size)
CONTEXT_LIMIT = 5        # number of context chunks passed to RAGAS per sample


def _build_judge():
    api_key = os.getenv("JUDGE_GROQ") or os.getenv("GROQ_API_KEY")
    client = AsyncOpenAI(api_key=api_key, base_url=GROQ_BASE_URL)
    # gpt-oss judges are reasoning models: hidden reasoning tokens count against
    # max_tokens, and ragas' 1024 default ran out before the JSON verdict was written.
    llm = llm_factory(JUDGE_MODEL, provider="openai", client=client,
                      max_tokens=JUDGE_MAX_TOKENS, reasoning_effort=JUDGE_REASONING_EFFORT)
    embeddings = HuggingFaceEmbeddings(
        model="sentence-transformers/all-MiniLM-L6-v2",
        use_api=False,
    )
    return llm, embeddings

async def _cooldown(seconds: int, label: str, status_cb=None):
    msg = f"⏳ {seconds}s cooldown after {label} (Groq TPM buffer)..."
    if status_cb:
        status_cb(msg)
    for _ in range(seconds // 10):
        await asyncio.sleep(10)
    if status_cb:
        status_cb(f"✅ Ready — starting next experiment.")
        
        
def _prep_samples(golden_dataset: dict) -> list:
    """
    Returns only samples with actual_response populated.
    Truncates contexts to CONTEXT_TRUNCATE chars and limits to CONTEXT_LIMIT chunks
    so a single RAGAS LLM call stays well under the 6,000 TPM ceiling.
    (Live contexts from Qdrant are ~1,500 chars each — without truncation a single
    Faithfulness request exceeds 7,000 tokens which hard-fails on the on_demand tier.)
    """
    valid = []
    for s in golden_dataset["rag_samples"]:
        response = s.get("actual_response", "").strip()
        if not response:
            continue
        # Score only what the pipeline actually retrieved. Never substitute the
        # golden relevant_contexts here — that grades the answer key against itself
        # and pins Context Precision at 1.0 regardless of real retrieval quality.
        raw_contexts = [c.removeprefix("CONTENT: ") for c in (s.get("actual_contexts") or [])]
        contexts = [c[:CONTEXT_TRUNCATE] for c in raw_contexts[:CONTEXT_LIMIT]]
        if not contexts:
            contexts = ["(no context was retrieved)"]
        valid.append({**s, "actual_contexts": contexts})
    return valid


def _score_df(metric_key: str, samples: list, scores) -> pd.DataFrame:
    return pd.DataFrame([
        {"question": s["question"][:65], metric_key: round(float(r.value), 3)}
        for s, r in zip(samples, scores)
    ])


async def _batched_score(metric, inputs: list, samples: list, status_cb=None, label: str = "") -> list:
    """
    Runs abatch_score in chunks of GENERAL_BATCH_SIZE with cooldowns between chunks.
    Keeps each burst under 6,000 TPM on Groq's on_demand tier.
    """
    all_scores = []
    batches = [inputs[i : i + GENERAL_BATCH_SIZE] for i in range(0, len(inputs), GENERAL_BATCH_SIZE)]
    for b_idx, batch in enumerate(batches):
        if b_idx > 0:
            await _cooldown(COOLDOWN_MINI, f"{label} batch {b_idx}", status_cb)
        scores = await metric.abatch_score(batch)
        all_scores.extend(scores)
    return all_scores

# (key, display name, metric factory, sample -> ragas input)
METRIC_SPECS = [
    ("faithfulness", "Faithfulness",
     lambda llm, emb: Faithfulness(llm=llm),
     lambda s: {"user_input": s["question"], "response": s["actual_response"],
                "retrieved_contexts": s["actual_contexts"]}),
    ("answer_relevancy", "Answer Relevancy",
     lambda llm, emb: AnswerRelevancy(llm=llm, embeddings=emb),
     lambda s: {"user_input": s["question"], "response": s["actual_response"]}),
    ("context_precision", "Context Precision",
     lambda llm, emb: ContextPrecision(llm=llm),
     lambda s: {"user_input": s["question"], "reference": s["reference"],
                "retrieved_contexts": s["actual_contexts"]}),
    ("context_recall", "Context Recall",
     lambda llm, emb: ContextRecall(llm=llm),
     lambda s: {"user_input": s["question"], "reference": s["reference"],
                "retrieved_contexts": s["actual_contexts"]}),
    ("answer_correctness", "Answer Correctness",
     lambda llm, emb: AnswerCorrectness(llm=llm, embeddings=emb),
     lambda s: {"user_input": s["question"], "response": s["actual_response"],
                "reference": s["reference"]}),
]


async def run_all_metrics(golden_dataset: dict, status_cb=None, only=None, on_metric_done=None) -> dict:
    """
    Runs the RAGAS experiments. Returns dict keyed by metric name → DataFrame.
    status_cb(message: str) is called for live UI updates.
    only: optional list of metric keys to run (default: all five).
    on_metric_done(key, df): called after each metric so callers can persist
    results incrementally — a daily-quota stop mid-run then loses nothing finished.
    """
    judge_llm, ragas_embeddings = _build_judge()
    samples = _prep_samples(golden_dataset)

    if not samples:
        raise ValueError("No samples with actual_response found. Run Phase 1 first.")

    specs = [spec for spec in METRIC_SPECS if not only or spec[0] in only]
    results = {}

    with logfire.span("🧪 Eval Phase 2 — All Metrics", total_samples=len(samples)):
        for n, (key, label, make_metric, to_input) in enumerate(specs, 1):
            if n > 1:
                await _cooldown(COOLDOWN_STANDARD, specs[n - 2][1], status_cb)
            if status_cb:
                status_cb(f"🧪 Exp {n}/{len(specs)} — {label} ({len(samples)} samples)...")
            with logfire.span(f"🧪 Exp {n} — {label}"):
                scores = await _batched_score(
                    make_metric(judge_llm, ragas_embeddings),
                    [to_input(s) for s in samples], samples, status_cb, label,
                )
                df = _score_df(key, samples, scores)
                results[key] = df
                mean_val = round(df[key].mean(), 3)
                logfire.info(f"🧪 {label} done", avg=mean_val)
                if status_cb:
                    status_cb(f"✅ RESULT {label} mean={mean_val}")
                if on_metric_done:
                    on_metric_done(key, df)

        if status_cb:
            status_cb(f"✅ All {len(specs)} experiments complete!")

    return results
