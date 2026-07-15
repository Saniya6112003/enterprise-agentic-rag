<div align="center">

# Enterprise Agentic RAG
### LangGraph Planner-Retriever-Responder · NeMo Guardrails · Portkey Gateway · RAGAS Evals

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![LangGraph](https://img.shields.io/badge/LangGraph-Agentic%20Core-1C3C3C?style=flat-square&logo=langchain&logoColor=white)](https://www.langchain.com/langgraph)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110%2B-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Qdrant](https://img.shields.io/badge/Qdrant-Vector%20DB-DC244C?style=flat-square&logo=qdrant&logoColor=white)](https://qdrant.tech)
[![Streamlit](https://img.shields.io/badge/Streamlit-UI-FF4B4B?style=flat-square&logo=streamlit&logoColor=white)](https://streamlit.io)
[![License: MIT](https://img.shields.io/badge/License-MIT-22c55e?style=flat-square)](LICENSE)

**A guardrailed, observable RAG agent that tells real technical documentation apart from noise — instead of trusting whatever the vector search hands it.**

[Architecture](#architecture) · [Evaluation Framework](#evaluation-framework) · [Quick Start](#quick-start) · [Documentation](#documentation-index)

</div>

---

## The Problem

Most RAG systems treat every query and every retrieved chunk the same way. That breaks down in two places:

1. **Query intent** — "Hi" and "How do I configure Intel SRIOV on Kubernetes?" get pushed through the exact same retrieval + generation path, wasting a vector search on small talk and adding latency to every conversational turn.
2. **Chunk trust** — a vector index full of thousands of documents will happily return semantically-close chunks that are irrelevant noise (a random research PDF that happens to share vocabulary) right alongside the one chunk that actually answers the question. Nothing stops the generator from citing the noise.

On top of that, most RAG demos have no safety gate — jailbreaks, prompt injection, and off-topic requests flow straight into the LLM — and no way to prove the system is actually working beyond "it looked fine when I tried it."

---

## The Approach

This system is built around three ideas:

1. **Route before you retrieve.** A **Planner** node classifies intent first. Conversational turns go straight to the **Responder** using LangGraph's `MemorySaver` for history; only technical queries pay the cost of a vector search.
2. **Don't trust retrieval blindly.** Every technical query goes through **Qdrant Cloud** vector search (top-15) followed by a local **FlashRank** semantic reranker that keeps only the top-5 most relevant chunks — separating "True Data" (grounded, on-topic documentation) from "Noisy Data" (semantically similar but irrelevant) before it ever reaches the LLM.
3. **Guard the edges, observe the middle.** **NeMo Guardrails** blocks jailbreak/injection/off-topic input before the Planner ever sees it. Every node emits traces to **Pydantic Logfire** and **LangSmith**, and a dedicated **RAGAS** evaluation suite scores the pipeline on 6 independent failure modes rather than one vibe check.

```mermaid
graph TD
    User((User)) --> UI[Streamlit UI]
    UI --> API[FastAPI /query]
    API --> Guard{NeMo Guardrails}
    Guard -->|Blocked| UI
    Guard -->|Pass| Planner{Planner Node}
    Planner -->|Conversational| Responder[Responder Node]
    Planner -->|Technical| Retriever[Retriever Node]
    Retriever --> Reranker[FlashRank Local Reranker]
    Reranker --> Responder
    Responder --> UI
    Responder -.-> Memory[(LangGraph MemorySaver)]
```

---

## Key Features

- **Agentic Intelligence** — LangGraph for cyclic reasoning, multi-step planning, and conversation memory.
- **Guardrails** — NeMo Guardrails gate blocks off-topic, jailbreak, and injection inputs before any retrieval.
- **LLM Gateway** — Portkey routes all LLM calls with automatic fallback between primary and backup Groq keys.
- **Enterprise Search** — Qdrant Cloud for high-performance vector search + FlashRank for local semantic reranking.
- **Gemini Embeddings** — Google `gemini-embedding-2-preview` (3072-dim) via `langchain-google-genai`.
- **Local Document Parsing** — PDF, HTML, TXT, DOCX, PPTX parsed entirely on-device — no external OCR service.
- **Observability** — Full trace nesting with **Pydantic Logfire** and **LangSmith** across every agent node.
- **Evaluation Suite** — RAGAS-powered eval pipeline (6 metrics) with a dedicated Streamlit demo app.

---

## Architecture

```mermaid
graph LR

    subgraph UI ["Interface Layer"]
        direction TB
        CHAT["Streamlit Chat UI"]
        EVAL_UI["Streamlit Eval App"]
    end

    subgraph SAFETY ["API + Safety"]
        direction TB
        API["FastAPI /query"]
        GR{"NeMo Guardrails"}
    end

    subgraph AGENT ["LangGraph Agentic Core"]
        direction TB
        PL["Planner\nIntent Classification"]
        RT["Retriever\nVector Search"]
        RS["Responder\nAnswer Generation"]
        MEM[("MemorySaver\nConversation History")]
    end

    subgraph RETRIEVAL ["Retrieval Layer"]
        direction TB
        QD[("Qdrant Cloud\nVector DB")]
        FR["FlashRank\nLocal Reranker"]
    end

    subgraph GATEWAY ["LLM Gateway"]
        direction TB
        PK["Portkey\nUnified Gateway"]
        G1["Groq Primary\nLlama 3.3 · 70B"]
        G2["Groq Fallback\nLlama 3.1 · 8B"]
    end

    subgraph INGEST ["Ingestion Pipeline"]
        direction TB
        LOADER["Document Loaders\nPDF · HTML · DOCX · PPTX · TXT"]
        PARSED[("processed_data/\nLocal JSON Chunks")]
        EMB["Gemini Embeddings\ngemini-embedding-2-preview · 3072-dim"]
    end

    subgraph OBS ["Observability"]
        direction LR
        LF["Pydantic Logfire"]
        LS["LangSmith Tracing"]
    end

    subgraph EVALS ["RAGAS Evaluation Suite"]
        direction LR
        GD[("Golden Dataset\n15 Samples · 6 Guardrail Tests")]
        RAGAS["RAGAS Metrics\nFaithfulness · Relevancy\nPrecision · Recall · Correctness"]
        TC["Tool Correctness\nJaccard · Zero LLM"]
        JUDGE["Judge LLM\nGroq · JUDGE_GROQ Key"]
    end

    CHAT -->|query| API
    API --> GR
    GR -->|blocked| CHAT
    GR -->|pass| PL
    PL -->|conversational| RS
    PL -->|technical| RT
    RT --> QD
    QD --> FR
    FR --> RS
    RS --> PK
    PL --> PK
    PK --> G1
    PK -.->|fallback| G2
    RS -.-> MEM
    MEM -.-> PL

    LOADER --> PARSED
    PARSED --> EMB
    EMB --> QD

    EVAL_UI -->|phase 1| API
    GD --> RAGAS
    GD --> TC
    RAGAS --> JUDGE

    API -.->|spans| LF
    AGENT -.->|traces| LS

    classDef ui        fill:#3B82F6,stroke:#1D4ED8,color:#fff,rx:8
    classDef safety    fill:#EF4444,stroke:#B91C1C,color:#fff,rx:8
    classDef agent     fill:#8B5CF6,stroke:#6D28D9,color:#fff,rx:8
    classDef retrieval fill:#10B981,stroke:#047857,color:#fff,rx:8
    classDef gateway   fill:#F59E0B,stroke:#B45309,color:#fff,rx:8
    classDef ingest    fill:#6366F1,stroke:#4338CA,color:#fff,rx:8
    classDef obs       fill:#14B8A6,stroke:#0F766E,color:#fff,rx:8
    classDef evals     fill:#EC4899,stroke:#BE185D,color:#fff,rx:8
    classDef memory    fill:#7C3AED,stroke:#5B21B6,color:#fff,rx:8

    class CHAT,EVAL_UI ui
    class API,GR safety
    class PL,RT,RS agent
    class QD,FR retrieval
    class PK,G1,G2 gateway
    class LOADER,PARSED,EMB ingest
    class LF,LS obs
    class GD,RAGAS,TC,JUDGE evals
    class MEM memory
```

> Full portal and compact views of this diagram, plus a sequence-level walkthrough, live in [ARCHITECTURE.md](ARCHITECTURE.md).

---

## Key Technical Decisions

| Decision | Why |
|----------|-----|
| **Guardrails run before the Planner, not after** | Blocking jailbreak/injection/off-topic input at the door means the agent never has to reason about — or accidentally act on — adversarial input |
| **Logfire configured before any other import in `app/main.py`** | Any module-level `logfire.*` call that fires before `logfire.configure()` silently "poisons" the process into a no-op tracer for the rest of its life — see [Known Gotchas](DOCS/06_KNOWN_GOTCHAS.md) |
| **Lazy-loaded Gemini + FlashRank clients** | Initializing ML models/SDKs at import time delays FastAPI's health check and risks the same Logfire poisoning bug — both are loaded on first use instead |
| **Portkey gateway with primary + fallback Groq keys** | A single rate-limited or down provider key doesn't take the whole app offline |
| **FlashRank reranker runs locally, not as a hosted API** | Zero added network hop and zero extra latency between retrieval and generation |
| **top-15 retrieved → reranked down to top-5** | Wide recall from Qdrant, then reranking trades that recall for precision before the noisy tail reaches the LLM |
| **Separate `JUDGE_GROQ` key for RAGAS evals** | A long eval run firing dozens of judge-LLM calls can't rate-limit the same key the production app depends on |

---

## Evaluation Framework

Every pipeline change is checked against a **15-sample golden dataset** (real Kubernetes/Databricks docs) plus **6 guardrail test cases**, scored across 6 independent failure modes — so "it looked fine when I tried it" isn't the bar.

| # | Metric | Layer | What it catches | Score of 1.0 means |
|---|--------|-------|------------------|---------------------|
| 1 | **Faithfulness** | Generation | Answer invents facts not in the retrieved context | Zero hallucination |
| 2 | **Answer Relevancy** | Generation | Answer drifts off-topic from the question asked | Perfectly on-topic |
| 3 | **Context Precision** | Retrieval | Noisy chunks ranked above relevant ones | Best chunks ranked first |
| 4 | **Context Recall** | Retrieval | Retriever misses a chunk the answer actually needed | Nothing important missed |
| 5 | **Answer Correctness** | Generation | Answer disagrees with the known ground truth | Factually identical |
| 6 | **Tool Correctness** | Agent / Planner | Planner routes to the wrong tool (Jaccard, zero LLM cost) | Right tool every time |

| Score | Verdict | Action |
|-------|---------|--------|
| ≥ 0.75 | 🟢 Good | Ship it |
| 0.50 – 0.74 | 🟡 Fair | Investigate before shipping |
| < 0.50 | 🔴 Poor | Fix before shipping |

Faithfulness, Relevancy, Precision, Recall, and Correctness run through **RAGAS** with a Groq judge model kept on a separate API key; Tool Correctness is pure Jaccard set-overlap with no LLM involved. Full methodology, token budgeting, and rate-limit strategy: [DOCS/10_EVALS.md](DOCS/10_EVALS.md) and [DOCS/11_EVALS_PIPELINE.md](DOCS/11_EVALS_PIPELINE.md).

---

## Project Structure

```text
├── app/
│   ├── agents/
│   │   └── nodes/       # Planner, Retriever, Responder LangGraph nodes
│   ├── gateway/         # Portkey LLM gateway — primary + fallback Groq routing
│   ├── guardrails/      # NeMo Guardrails input/output filtering
│   ├── ingestion/
│   │   ├── chunking/    # Paragraph-based text splitter (1500 char max)
│   │   └── loaders/     # Local parsers — PDF (pypdf), HTML, TXT, DOCX, PPTX
│   ├── services/
│   │   └── retrieval/   # Gemini embeddings + Qdrant search + FlashRank reranking
│   ├── config.py        # Centralized environment variable management
│   └── main.py          # FastAPI entrypoint — guardrails gate + /query endpoint
├── evals/               # RAGAS evaluation suite + Streamlit 3-tab demo
├── ui/                  # Streamlit chat interface with reasoning step transparency
├── processed_data/      # Auto-generated — parsed & chunked JSON output per document
├── DOCS/                # Architectural and operational guides (11 docs)
├── DATA/                # Sample datasets (True vs Noisy documentation)
└── requirements.txt     # Pinned dependencies
```

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Orchestration | LangChain + LangGraph |
| LLMs | Groq (Llama 3.3 70B) via **Portkey** gateway |
| Guardrails | NeMo Guardrails |
| Vector DB | Qdrant Cloud |
| Reranking | FlashRank (local, zero-latency) |
| Embeddings | Gemini `gemini-embedding-2-preview` (3072-dim) |
| Document Parsing | pypdf + pdfplumber (local, no OCR service) |
| Observability | Pydantic Logfire + LangSmith |
| Evaluation | RAGAS + custom Tool Correctness (Jaccard) |

---

## Quick Start

### 1 — Install

```powershell
git clone https://github.com/Saniya6112003/enterprise-agentic-rag.git
cd enterprise-agentic-rag
python -m venv tenvv
.\tenvv\Scripts\activate
pip install -r requirements.txt
```

### 2 — Configure environment

Create a `.env` file with the following keys:

```env
# Groq Reasoning Engine (Llama 3.3)
GROQ_API_KEY = ""
GROQ_FALLBACK_API_KEY = ""          # second Groq key, or same as primary

# Portkey LLM Gateway
PORTKEY_API_KEY = ""

# Qdrant Vector DB
QDRANT_API_KEY = ""
QDRANT_CLUSTER_ENDPOINT = ""        # e.g. https://your-cluster.cloud.qdrant.io:6333

# Pydantic Logfire Observability
LOGFIRE_TOKEN = ""

# LangSmith
LANGSMITH_TRACING = true
LANGSMITH_ENDPOINT = https://api.smith.langchain.com
LANGSMITH_API_KEY = ""
LANGSMITH_PROJECT = ""

# Streamlit UI → FastAPI
BACKEND_URL = ""                    # e.g. http://localhost:8000

# Eval judge LLM (keep separate from main key to avoid rate-limiting the live app)
JUDGE_GROQ = ""

# Gemini Embeddings
GEMINI_API_KEY = ""
```

### 3 — Run data ingestion

Parses all documents in `DATA/`, chunks them, saves metadata to `processed_data/`, and indexes vectors into Qdrant.

```powershell
python -m app.ingestion.processor DATA --wipe
```

> Pass `--wipe` to drop and recreate the Qdrant collection. Omit it to append to an existing collection.

### 4 — Launch the app

```powershell
# Terminal 1 — FastAPI backend
uvicorn app.main:app --reload --port 8000

# Terminal 2 — Streamlit UI
streamlit run ui/app.py
```

### 5 — Run the eval suite (optional)

```powershell
# Requires the FastAPI backend running on :8000
streamlit run evals/app.py
```

---

## Documentation Index

| # | Guide | What it covers |
|---|-------|---------------|
| 01 | [System Overview](DOCS/01_SYSTEM_OVERVIEW.md) | High-level vision and end-to-end flow |
| 02 | [Ingestion Engine](DOCS/02_INGESTION_ENGINE.md) | Document parsing and indexing pipeline |
| 03 | [Node Intelligence](DOCS/03_NODE_INTELLIGENCE.md) | Planner, Retriever, Responder internals |
| 04 | [Observability](DOCS/04_TRACING_AND_OBSERVABILITY.md) | Logfire + LangSmith tracing |
| 05 | [Environment Variables](DOCS/05_ENVIRONMENT_VARIABLES.md) | All env vars and configuration reference |
| 06 | [Known Gotchas](DOCS/06_KNOWN_GOTCHAS.md) | Non-obvious bugs and architectural decisions |
| 07 | [FlashRank Reranking](DOCS/07_FLASHRANK_RERANKING.md) | Local semantic reranker deep-dive |
| 08 | [Guardrails](DOCS/08_GUARDRAILS.md) | NeMo Guardrails implementation |
| 09 | [LLM Gateway](DOCS/09_LLM_GATEWAY.md) | Portkey routing, fallback, and observability |
| 10 | [Evals](DOCS/10_EVALS.md) | RAGAS metrics theory and token budget |
| 11 | [Evals Pipeline](DOCS/11_EVALS_PIPELINE.md) | Live eval pipeline and Streamlit demo |

---

## Connect & Collaborate

I'm Saniya, the developer behind this project. I'm passionate about building reliable, observable AI systems and welcome your engagement.

**Developer:** Saniya Randive
**Contribute:** Found a bug or have an idea for a feature? Please open an [Issue](https://github.com/Saniya6112003/enterprise-agentic-rag/issues) or submit a [Pull Request](https://github.com/Saniya6112003/enterprise-agentic-rag/pulls) in this repository.
**Let's connect:** [![LinkedIn](https://img.shields.io/badge/LinkedIn-Saniya%20Randive-0A66C2?style=flat-square&logo=linkedin&logoColor=white)](https://www.linkedin.com/in/saniya-randive374628/)

---

<div align="center">

*Distinguishing signal from noise in enterprise documentation —  
grounded answers, guarded inputs, and traceable reasoning at every step.*

</div>
