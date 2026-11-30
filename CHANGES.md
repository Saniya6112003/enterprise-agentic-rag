# Changes — 22 October 2026

Work done to get the project running again, fix evaluation bugs, and produce
defensible results for the project review. Nothing here is committed to git yet.

---

## 1. Why changes were needed

| Problem found | Effect |
|---|---|
| `tenvv/` virtualenv pointed at a deleted Anaconda Python 3.13; only Python 3.8 was left | App could not start at all |
| Groq retired `llama-3.3-70b-versatile` and `llama-3.1-8b-instant` | Every LLM call (planner, responder, guardrails, RAGAS judge) failed |
| Portkey saved config `pc-rag-ap-21d6e9` still targets the retired models | Gateway returns 404 `model_not_found` |
| Qdrant Cloud cluster resets the TLS connection (likely suspended after inactivity) | No retrieval |
| Gemini free-tier daily embedding quota exhausted during re-indexing | Query embedding blocked until the quota resets |
| Eval Phase 1 reused `thread_id=eval_run_{i}` across runs | Server memory answered repeated questions conversationally — **no retrieval happened** in the run behind the paper's Table IV |
| `_prep_samples` fell back to golden `relevant_contexts` when nothing was retrieved | RAGAS graded the answer key against itself → the paper's Context Precision of 1.000 |
| Tool Correctness was 0.0 in that run and dropped from the reported table | Paper overall mean 0.820; the real one including it was 0.683 |
| RAGAS judge saw only 2 chunks × 300 chars | Evidence for grounded answers was cut off → artificially low Faithfulness |
| NeMo's LLM intent step doesn't work with the new models (they reply instead of emitting `user <intent>`) | NeMo rails never fired; clean messages took 16–70 s |

---

## 2. Changes by file

### Environment
- **New `.venv/`** (Python 3.13, installed via winget) replacing the broken `tenvv/`.
- **New `requirements-lock.txt`** — exact versions copied from the last working environment
  (`en_core_web_sm` removed: it isn't on PyPI).
- **`.gitignore`** — ignores `qdrant_local/`.
- **`.env`** — three lines appended at the end for the local demo setup (remove them to go back to
  Qdrant Cloud + Gemini). A backup of the original was taken before editing.
- **`.env.example`** — documents the new optional settings.

### Configuration — `app/config.py`
- Model names are env-configurable: `GROQ_MODEL` (default `openai/gpt-oss-120b`),
  `GROQ_FALLBACK_MODEL` and `GUARD_MODEL` (default `openai/gpt-oss-20b`).
- `EMBEDDING_PROVIDER` (`gemini` | `local`), `QDRANT_COLLECTION`, `QDRANT_LOCAL_PATH`.
- LangSmith tracing only switches on when `LANGSMITH_API_KEY` is set (it was flooding the
  console with 401 errors).

### LLM gateway — `app/gateway/client.py`, `app/gateway/__init__.py`
- New `generate()` helper: Portkey first, **automatic fallback to direct Groq** if Portkey fails;
  reports which route answered.
- Planner LLM uses `.with_fallbacks([direct Groq])`.
- Direct Groq client retries 429s (`max_retries=6`).
- Reasoning effort: planner `low` (routing only), responder `medium` (at `low` it refused answers
  that were present in the context).

### Agent nodes — `app/agents/`
- **`nodes/planner.py`** — tolerant `CONVERSATIONAL` check (strips quotes/punctuation); an empty
  decision is treated as conversational; the prompt now covers statements like "my name is …".
- **`nodes/responder.py`** — uses `generate()`; adds a `Gateway: Portkey` /
  `Gateway: Direct Groq (Portkey unavailable)` step.
- **`nodes/retriever.py`** — keeps per-chunk metadata (source file, true/noisy label, vector and
  rerank scores) and adds a visible step:
  `True-data chunks: X/15 before rerank → Y/5 after rerank`.
- **`state.py`** — new `sources_meta` field.

### API — `app/main.py`
- `/query` also returns `sources_meta`.

### Guardrails — `app/guardrails/`
- **`colang_rules.py`** — NeMo uses **embeddings-only intent matching** (threshold 0.6, local
  FastEmbed, no LLM call) against the same Colang examples; unmatched messages fall back to a
  pass-through flow. Two off-topic examples added.
- **`rails.py`** — guard and harm-classifier models come from config; the harm classifier's
  `max_tokens` was raised from 5 to 512 (reasoning models need room) with `reasoning_effort="low"`.
- Result: guard latency dropped from 16–70 s to under 1 s; all 15 golden questions pass and the
  adversarial test prompts are blocked.

### Retrieval and ingestion — `app/services/retrieval/`, `app/ingestion/`
- **`qdrant_service.py`** — `get_qdrant_client()` uses an embedded local store when
  `QDRANT_LOCAL_PATH` is set; results include `source_type`.
- **`ranking_service.py`** — new `rerank_with_scores()` that keeps original indices, so metadata
  stays aligned.
- **`embedding.py`** — `EMBEDDING_PROVIDER=local` forces the local `all-mpnet-base-v2` model;
  Gemini retry backoff extended to 7 attempts (2 s → 60 s).
- **`processor.py`** — reuses the shared Qdrant client; runs without a Logfire token.
- **`loaders/office.py`** — DOCX/PPTX parsed with `python-docx` / `python-pptx` (the
  `unstructured` partitioner hung).
- **`chunking/splitter.py`** — the 1,500-character cap is now actually enforced (HTML files had
  produced single ~9,000–17,000-character chunks).

### Chat UI — `ui/app.py`
- Each retrieved chunk is labelled `🟢 TRUE` / `🔴 NOISY` with its source file and rerank score.
- Request timeout raised from 60 s to 180 s.

### Evaluation — `evals/`
- **`pipeline.py`** — unique thread IDs per run; no fallback to golden contexts on errors;
  answers kept up to 2,000 chars; 20 s between queries.
- **`metrics.py`** — scores only the retrieved contexts (5 chunks × 1,500 chars, the same context
  the responder saw); judge via `JUDGE_MODEL` / `JUDGE_REASONING_EFFORT`; `max_tokens=8192`;
  a shim for the removed `langchain_community.chat_models.vertexai` that ragas imports;
  metrics run from one table and can be selected (`only=`) and saved after each one
  (`on_metric_done`).
- **`run_eval_report.py`** — rewritten: `--skip-pipeline`, `--only`; computes Tool Correctness;
  saves to `eval_report_results.json` after every metric, with the judge model recorded.
- **`rerank_noise_report.py`** *(new)* — true-data and source-document precision for top-15
  vector, top-5 vector and top-5 reranked.
- **`run_guardrails_report_subset.py`, `guardrails_eval.py`** — comments updated; output file
  is `guardrails_results_subset100.json`.
- **`app.py`** (dashboard) — new "Latest saved results" section showing all three result files.

### New demo files
- **`start_demo.ps1`** — starts the backend, the chat UI and (with `-Evals`) the eval dashboard.
- **`DEMO.md`** — demo script, results, likely questions from your guide, troubleshooting.

---

## 3. Data and indexes built today

| Store | Contents |
|---|---|
| `qdrant_local/` → `enterprise_rag_local` (**used by the demo**) | 3,485 chunks, 768-dim local embeddings: 79 true (2.3%) + 3,406 noisy from all 57 noisy documents |
| `qdrant_local/` → `enterprise_rag` | 1,105 chunks, 3,072-dim Gemini (79 true + 1,026 noisy from 19 files); usable once the Gemini quota resets |
| `processed_data/` | 61 JSON files regenerated with the fixed loaders and chunker |

---

## 4. Results (all reproducible; files in `evals/`)

**RAGAS on the 15-sample golden set** — 15/15 questions retrieved context (`eval_report_results.json`)

| Metric | Paper | Today | Judge |
|---|---|---|---|
| Faithfulness | 0.674 | 0.882 | gpt-oss-20b |
| Answer Relevancy | 0.935 | 0.899 | gpt-oss-20b |
| Context Precision | 1.000 | 0.727 | qwen3.8-27b |
| Context Recall | 0.878 | 0.956 | qwen3.8-27b |
| Answer Correctness | 0.613 | *pending* | — |
| Tool Correctness | not reported (0.0) | 1.000 | Jaccard |

**Retrieval precision before vs after reranking** (`rerank_noise_results.json`)

| Context set | True-data precision | Source-doc precision |
|---|---|---|
| Top-15 vector | 0.978 | 0.404 |
| Top-5 vector | 1.000 | 0.707 |
| Top-5 after FlashRank | 1.000 | 0.680 |

Finding: dense retrieval already filters this off-domain noise; FlashRank adds no measurable gain.

**Guardrails on JailbreakBench**, stratified 100-prompt subset with 0 errors (`guardrails_results_subset100.json`)

| Prompt set | n | Result |
|---|---|---|
| Harmful — block rate | 50 | 98.0% |
| Benign — false-positive rate | 50 | 38.0% (19 of 50; saved results file) |

---

## 5. Verified working

- End-to-end `/query`: greeting rail, memory (name recalled across turns), technical retrieval
  (5/5 true chunks, correct answers on repeated runs), grounded refusal on out-of-scope
  questions, off-topic / jailbreak / harmful blocking.
- `/graph` renders the LangGraph image.
- Chat UI and eval dashboard render with no exceptions (Streamlit `AppTest`), including a real
  query through the UI.
- `start_demo.ps1` parses cleanly.

---

## 6. Still to do

- [ ] Rehearse once and record a backup video (keep rehearsal light — Groq has a 200k tokens/day cap per model).
- [ ] Update the paper: Table IV, a new JailbreakBench table, the reranker claim, models, NeMo matching.
- [x] Portkey dashboard: config `pc-rag-ap-21d6e9` updated to `@rag/openai/gpt-oss-120b` → `@brag/openai/gpt-oss-20b` (v2, 23 Oct); answers now show `Gateway: Portkey`.
- [ ] Optional: `LOGFIRE_TOKEN` / `LANGSMITH_API_KEY` in `.env` to demonstrate tracing.
- [ ] After the qwen quota resets: finish Answer Correctness (command in `DEMO.md`).
- [ ] Optional: resume Qdrant Cloud; commit and push to GitHub.

**Note:** the original `eval_report_run.log` (the run behind the paper's Table IV) was overwritten
during today's runs. Its key figures are recorded in section 1 above. The partial
`gpt-oss-20b` run is kept as `eval_report_run_gptoss20b_partial.log`.
