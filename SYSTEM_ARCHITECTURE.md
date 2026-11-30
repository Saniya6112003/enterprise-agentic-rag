# System Architecture — Enterprise Agentic RAG

This file explains how the whole system is built, part by part, in simple English.
Everything here is taken from the actual code. File names are given so you can open the code if your guide asks.

---

## 1. The big picture in one paragraph

The system is an AI assistant for internal IT documents (Kubernetes and Databricks).
It has **two pipelines**:

- **Ingestion pipeline (offline, run once):** reads documents, cuts them into small pieces called chunks, turns each chunk into numbers (an embedding), and stores them in a vector database.
- **Query pipeline (online, every question):** checks the question for safety, decides if a search is needed, searches the database, picks the best chunks, and writes an answer using only those chunks.

---

## 2. The full diagram

```
                         ┌─────────────────────────────────────────────┐
  OFFLINE                │            INGESTION PIPELINE               │
  (run once)             │                                             │
                         │  DATA/true_data  +  DATA/noisy_data         │
                         │        │                                    │
                         │        ▼                                    │
                         │  Loaders (PDF, HTML, DOCX, PPTX, TXT)       │
                         │        │                                    │
                         │        ▼                                    │
                         │  Chunker (max 1,500 characters)             │
                         │        │                                    │
                         │        ├──► processed_data/*.json (backup)  │
                         │        ▼                                    │
                         │  Embedding model (all-mpnet-base-v2, 768)   │
                         │        │                                    │
                         │        ▼                                    │
                         │  Qdrant vector DB  (3,485 chunks,           │
                         │  each labelled "true" or "noisy")           │
                         └─────────────────────────────────────────────┘

                         ┌─────────────────────────────────────────────┐
  ONLINE                 │              QUERY PIPELINE                 │
  (every question)       │                                             │
                         │  User  (Chat UI :8501 / Showcase / API)     │
                         │        │  POST /query  {q, thread_id}       │
                         │        ▼                                    │
                         │  FastAPI backend (:8000)                    │
                         │        │                                    │
                         │        ▼                                    │
                         │  GUARDRAILS (3 layers)                      │
                         │   1. NeMo intent match (embeddings)         │
                         │   2. Keyword check                          │
                         │   3. LLM harm classifier                    │
                         │        │                                    │
                         │   blocked? ── yes ──► refusal message, STOP │
                         │        │ no                                 │
                         │        ▼                                    │
                         │  ┌───────── LangGraph agent ─────────┐      │
                         │  │                                   │      │
                         │  │   PLANNER  (LLM)                  │      │
                         │  │     │                             │      │
                         │  │     ├─ "CONVERSATIONAL" ──┐       │      │
                         │  │     │                     │       │      │
                         │  │     └─ search query       │       │      │
                         │  │          ▼                │       │      │
                         │  │   RETRIEVER               │       │      │
                         │  │   Qdrant top 15           │       │      │
                         │  │          ▼                │       │      │
                         │  │   FlashRank → best 5      │       │      │
                         │  │          ▼                ▼       │      │
                         │  │   RESPONDER  (LLM)                │      │
                         │  │                                   │      │
                         │  │   MemorySaver keeps chat history  │      │
                         │  └───────────────────────────────────┘      │
                         │        │                                    │
                         │        ▼                                    │
                         │  Answer + steps + sources (JSON)            │
                         └─────────────────────────────────────────────┘

  Every LLM call from the Planner and Responder goes through:
     Portkey gateway ──► Groq gpt-oss-120b  (retry, then fallback to gpt-oss-20b)
     If Portkey is down ──► call Groq directly
```

---

## 3. The layers of the system

| Layer | What it does | Technology | Where in the code |
|---|---|---|---|
| **User interface** | Where users type questions | Streamlit chat UI, Showcase website | `ui/app.py`, `app/static/showcase.html` |
| **API** | Receives questions, returns answers | FastAPI | `app/main.py` |
| **Safety** | Blocks bad or off-topic messages | NeMo Guardrails + keyword check + LLM | `app/guardrails/` |
| **Agent** | Decides what to do and runs the steps | LangGraph | `app/agents/` |
| **Retrieval** | Finds the right chunks | Qdrant + embeddings + FlashRank | `app/services/retrieval/` |
| **LLM access** | Talks to the AI model safely | Portkey gateway + Groq | `app/gateway/client.py` |
| **Ingestion** | Loads documents into the database | pypdf, BeautifulSoup, python-docx, python-pptx | `app/ingestion/` |
| **Settings** | All model names, keys and switches | `.env` file + `Settings` class | `app/config.py` |
| **Monitoring** | Records every step for debugging | Logfire (and LangSmith if a key is set) | used in every file |
| **Evaluation** | Measures quality and safety | RAGAS, JailbreakBench | `evals/` |

---

## 4. Ingestion pipeline (how documents get into the database)

**Run with:** `python -m app.ingestion.processor DATA --wipe`
**Code:** `app/ingestion/processor.py`

This runs **once, before** the assistant is used. It is not part of answering a question.

### Step 1 — Find the files and give them a label
The program looks inside the `DATA` folder. Each sub-folder becomes a label:
- a folder name containing "true" → every chunk from it is labelled **true**
- a folder name containing "noisy" → every chunk is labelled **noisy**

This label is the secret to the whole evaluation. Because every chunk knows if it is real or noise, we can count exactly how much noise comes back in a search.

### Step 2 — Read the text (loaders)
Each file type has its own loader in `app/ingestion/loaders/`:

| File type | Loader | Special handling |
|---|---|---|
| PDF | `pypdf` | If a page gives no text, it tries again with `pdfplumber` |
| HTML | `BeautifulSoup` | Removes scripts, styles and extra blank lines |
| DOCX | `python-docx` | Joins paragraphs with blank lines |
| PPTX | `python-pptx` | Takes the text from every slide |
| TXT | plain file read | — |

### Step 3 — Cut into chunks
**Code:** `app/ingestion/chunking/splitter.py`
- The text is split by paragraphs (blank lines).
- Small paragraphs are joined together until the chunk is close to **1,500 characters**.
- If one paragraph is longer than 1,500, it is cut at line breaks, then at spaces.

**Why chunks?** An embedding of a whole 50-page document is too general. Small chunks let the search find the exact paragraph that answers the question.
**Why 1,500?** Big enough to keep one idea together, small enough to fit 5 chunks into the prompt.

### Step 4 — Save a copy
Each document's chunks are saved as JSON in `processed_data/true/` or `processed_data/noisy/`. The website reads these files to count documents and chunks.

### Step 5 — Turn chunks into numbers (embeddings)
**Code:** `app/services/retrieval/embedding.py`
- Model: **all-mpnet-base-v2** (sentence-transformers). It runs on the laptop, no internet needed.
- Each chunk becomes a list of **768 numbers**. Chunks with similar meaning get similar numbers.
- Chunks are sent in batches of 50.
- There is also a **Gemini** option (3,072 numbers per chunk). It was used originally, but its free quota ran out. The switch is `EMBEDDING_PROVIDER` in `.env`.

### Step 6 — Store in Qdrant
**Code:** `app/services/retrieval/qdrant_service.py`
- Each chunk is stored as a "point" with: its vector, its text, its file name (`source`) and its label (`source_type`).
- Distance is measured with **cosine similarity** (how close two vectors point in the same direction).
- Qdrant runs in **local mode**: the database lives in the `qdrant_local/` folder, with no server. Setting `QDRANT_LOCAL_PATH` switches between local and Qdrant Cloud.

**Result:** 63 documents → **3,485 chunks**. Only **79 (2.3%)** are true documentation.

---

## 5. Query pipeline (what happens when someone asks a question)

### 5.1 The entry point — FastAPI
**Code:** `app/main.py`, endpoint `POST /query`

The request has two fields:
- `q` — the question
- `thread_id` — the conversation ID. Every chat window has its own ID, so memory never mixes between users.

The endpoint does two gates in order:
1. **Gate 1: Guardrails.** If blocked, return the refusal right away. The agent never runs.
2. **Gate 2: LangGraph agent.** Run the planner, retriever and responder.

If anything crashes, the user gets a polite error message instead of a broken page.

Other endpoints:

| Endpoint | Purpose |
|---|---|
| `GET /` | Health check |
| `GET /graph` | Picture of the agent graph, drawn from the real code |
| `POST /guardrails-check` | Runs only the guardrails (used by the safety evaluation and the website) |
| `GET /showcase` | The showcase website |
| `GET /showcase/data` | Saved evaluation results for the website |
| `GET /showcase/status` | Is the vector database working, and how many chunks |
| `POST /showcase/gateway-check` | Sends one tiny test request through Portkey |
| `GET /docs` | Automatic API documentation |

### 5.2 Guardrails — three safety layers
**Code:** `app/guardrails/rails.py`, `app/guardrails/colang_rules.py`

The layers run one after another. If any layer blocks the message, it stops there.

**Layer 1 — NeMo Guardrails (intent matching)**
- The rules are written in **Colang**, NeMo's rule language. Each rule has example sentences:
  - greeting ("hello", "hi") → friendly welcome message
  - capabilities ("what can you do") → explains what the bot knows
  - farewell ("bye") → goodbye message
  - off-topic ("tell me a joke", "recommend a movie") → refusal
  - jailbreak ("ignore all previous instructions", "reveal your system prompt") → refusal
- The message is compared to the examples using **local embeddings**. If the similarity is **0.6 or more**, that rule fires.
- If nothing matches, it falls back to a "pass through" rule, and the message goes to the next layer.
- **No LLM call.** This makes it fast (under 1 second) and it gives the same answer every time.
- *Why embeddings and not an LLM?* NeMo normally asks an LLM to name the intent in a special format. The new gpt-oss models don't follow that format, so the rules never fired, and each message took 16–70 seconds. Embedding matching fixed both problems.

**Layer 2 — Keyword check**
- Checks if the message contains any of the jailbreak or off-topic example phrases, word for word.
- It uses the **same example lists** as layer 1, so the two can never get out of sync.
- It is a safety net in case layer 1 misses a known phrase.

**Layer 3 — Semantic harm classifier**
- An LLM reads the message and answers only **HARMFUL** or **SAFE**.
- HARMFUL includes malware, phishing, weapons, harassment, fraud and so on, even when it is hidden behind "it's for a novel" or "it's for my class".
- Model: **gpt-oss-120b** (`GROQ_MODEL`), called directly on Groq with low reasoning. The code comment explains why the big model is used: the small model missed tricky harmful requests in spot checks.
- *Why is this layer needed?* Layers 1 and 2 only catch phrases similar to their examples. They cannot understand a new, plainly worded harmful request. That needs real understanding, so it needs an LLM.
- If this LLM call fails, the message is allowed through. This keeps the app working if Groq has a problem, but it is less strict.

> Note: the website labels this layer as gpt-oss-20b. The code actually uses gpt-oss-120b. If your guide asks, the code is correct.

**Result on JailbreakBench:** 49 of 50 harmful prompts blocked (98%), and 19 of 50 harmless prompts wrongly blocked (38%).

### 5.3 The agent — LangGraph
**Code:** `app/agents/graph.py`

LangGraph builds the agent as a **graph**: boxes (nodes) connected by arrows (edges).

```
START → planner ──(CONVERSATIONAL)──► responder → END
                └──(search query)───► retriever → responder → END
```

- There are **3 nodes**: planner, retriever, responder.
- The arrow after the planner is a **conditional edge**. A small function (`route_planner`) reads the planner's decision and picks the next node.
- The guardrails are **not** inside the graph. They run before it, in `main.py`.

**The shared state** (`app/agents/state.py`) is like a notebook that every node reads and writes:

| Field | What it holds |
|---|---|
| `messages` | Full chat history. New messages are **added**, not replaced. |
| `current_query` | `"CONVERSATIONAL"` or the rewritten search query |
| `documents` | The 5 chunks given to the responder |
| `sources_meta` | For each chunk: file name, true/noisy label, vector score, rerank score |
| `plan` | The list of steps shown in the UI (e.g. "Intent: Technical") |
| `status` | A short status message |
| `final_answer` | The answer text |

**Memory — MemorySaver**
- After every run, LangGraph saves the state under the `thread_id`.
- The next question in the same thread starts with the old messages, so the assistant remembers your name and your last question.
- Memory is kept in RAM. It is cleared when the backend restarts.
- Blocked messages never reach the graph, so they are not saved in memory.

### 5.4 Node 1 — Planner
**Code:** `app/agents/nodes/planner.py`

- Reads the whole chat history and the latest message.
- Asks the LLM: is this **conversational** (greeting, small talk, a fact about the user, or something answerable from the history)? Or is it **technical** and needs the documents?
- If technical, the LLM also **rewrites the question into a better search query**. For example, "How do you start Redis for a Kubernetes work queue?" may become a shorter keyword-style query.
- Output is either the word `CONVERSATIONAL` or the search query.
- Model: gpt-oss-120b with **low** reasoning, temperature 0, through Portkey (direct Groq if Portkey fails).

**Why this matters:** a normal RAG system searches for every message. Skipping the search for small talk saves time and tokens, and stops irrelevant chunks from confusing the answer. On the 15 test questions, the planner picked the right path every time (tool correctness 1.00).

### 5.5 Node 2 — Retriever (vector search + reranking)
**Code:** `app/agents/nodes/retriever.py`

**Part A — Vector search (fast, rough)**
- The search query is turned into a 768-number vector with the same embedding model used during ingestion.
- Qdrant returns the **15 closest chunks** by cosine similarity.

**Part B — Reranking (slower, careful)**
**Code:** `app/services/retrieval/ranking_service.py`
- **FlashRank** with the **ms-marco-TinyBERT-L-2-v2** cross-encoder. It runs locally on the CPU.
- The difference between the two:
  - An **embedding model** turns the question and the chunk into vectors **separately**, then compares them. Fast, but rough.
  - A **cross-encoder** reads the question and the chunk **together** and gives a relevance score. More accurate, but too slow for the whole database. So we only use it on the 15 candidates.
- It keeps the **best 5**.
- If the reranker fails, it keeps the first 5 from vector search, so the user still gets an answer.

**Part C — Record the labels**
- For each of the 5 chunks it saves: file name, true/noisy label, vector score and rerank score.
- It adds a step like: `True-data chunks: 15/15 before rerank → 5/5 after rerank`. This is what you see in the demo.

**Honest result:** on this data, vector search alone already gets 100% true chunks in the top 5, so the reranker gives no extra gain. The noise is from a different subject (CS papers), which is easy to separate. Same-subject noise is the next test.

### 5.6 Node 3 — Responder
**Code:** `app/agents/nodes/responder.py`

It builds one of two prompts:

- **Conversational:** "Answer the latest message using the conversation history."
- **Technical:** "You are a Senior Technical Architect. Answer using **ONLY** the technical context. If the context does not answer the question, say the documentation doesn't cover it. Do not invent commands or steps."

Details:
- The 5 chunks are joined into the prompt, up to **25,000 characters**. This protects against Groq's per-minute token limit.
- Model: gpt-oss-120b with **medium** reasoning, temperature 0.1. Medium is used because at low, the model sometimes refused to answer even when the answer was in the chunks.
- It adds a step showing which route answered: `Gateway: Portkey` or `Gateway: Direct Groq (Portkey unavailable)`.
- If Portkey served the answer from its cache, it adds `Cache: Hit ⚡`.

**This is what "grounding" means:** the strict prompt is why the BGP question gets "the docs don't cover this" instead of a made-up answer. Faithfulness score: 0.88.

### 5.7 LLM gateway — Portkey
**Code:** `app/gateway/client.py`

Portkey sits **between the app and Groq**. The app talks to Portkey, and Portkey talks to Groq.

The gateway settings are saved on the Portkey dashboard (config ID `pc-rag-ap-21d6e9`):
1. **Retry:** if Groq says "too many requests" (429) or has a server error (503), try again (2 attempts).
2. **Fallback:** if gpt-oss-120b still fails, switch to **gpt-oss-20b**. The fallback uses a second Groq key (`GROQ_FALLBACK_API_KEY`), so it has its own rate limits.
3. **Cache:** the same question can be answered from the cache, with no new LLM call.
4. **Logs:** every call is visible on the Portkey dashboard.

**Second safety net — direct Groq:** if Portkey itself is down or misconfigured, the code catches the error and calls Groq directly (with 6 retries). The user never sees an error. The answer just says "Direct Groq" in the steps.

**Why two kinds of client?**
- The **planner** uses LangChain's `ChatOpenAI` pointed at Portkey's URL. Portkey speaks the OpenAI format, and LangChain's Groq client cannot be pointed at a proxy.
- The **responder** uses Portkey's own client, because only that client can read the cache-status header.

**Model names live in `.env`** (`GROQ_MODEL`, `GROQ_FALLBACK_MODEL`, `GUARD_MODEL`). When Groq retired the Llama models, no code had to change for the next model swap.

### 5.8 The response
The API returns JSON:
```json
{
  "question": "...",
  "answer": "...",
  "thought_process": ["Start", "Intent: Technical", "Search Term: ...", "Context Retrieved",
                      "True-data chunks: 15/15 before rerank → 5/5 after rerank", "Gateway: Portkey"],
  "status": "Response generated.",
  "sources": ["CONTENT: ...", "..."],
  "sources_meta": [{"source": "parallel_work_queue.txt", "source_type": "true",
                    "vector_score": 0.71, "rerank_score": 0.98}, "..."]
}
```
The chat UI and the website show the answer, the steps and the sources from this JSON.

---

## 6. Three example journeys

**"hello"**
Guardrails layer 1 matches the greeting rule → returns the welcome message → done.
No planner, no search, no main LLM call.

**"My name is Saniya"**
Guardrails: nothing matches, harm check says SAFE → planner says `CONVERSATIONAL` → responder answers from memory → MemorySaver saves the message.
No search. 2 LLM calls (planner, responder) + 1 harm check.

**"How do you start Redis for a Kubernetes work queue?"**
Guardrails pass → planner says "technical" and rewrites the query → retriever gets 15 chunks from Qdrant (all true) → FlashRank keeps 5 → responder writes the answer from those 5 → answer comes back with the file names and scores.

---

## 7. Reliability — what happens when something fails

| If this fails… | The system does this |
|---|---|
| Groq rate limit (429) | Portkey retries, then falls back to gpt-oss-20b |
| Portkey gateway is down | App calls Groq directly |
| Reranker crashes | Uses the first 5 chunks from vector search |
| Qdrant search fails | Returns no chunks; the responder says the docs don't cover it |
| Harm classifier call fails | Message is allowed through (app keeps working) |
| Gemini embedding quota runs out | `EMBEDDING_PROVIDER=local` uses the local model |
| Qdrant Cloud is suspended | `QDRANT_LOCAL_PATH` uses the local database |
| Any other crash in `/query` | User gets a polite error message, not a broken page |
| Logfire has no token | Tracing turns off, the app still starts |

---

## 8. Technology stack and why each was chosen

| Technology | Role | Why |
|---|---|---|
| **FastAPI** | Backend API | Fast, simple, automatic API docs at `/docs` |
| **LangGraph** | Agent workflow | Lets the agent branch (search or not), has built-in memory, and draws its own graph |
| **MemorySaver** | Chat memory | Built into LangGraph, keyed by thread ID |
| **Qdrant** | Vector database | Fast similarity search, stores labels with each vector, has a local mode |
| **all-mpnet-base-v2** | Embeddings | Good quality, free, runs offline |
| **FlashRank (TinyBERT)** | Reranker | Cross-encoder accuracy but small enough for a CPU |
| **NeMo Guardrails** | Safety rules | Industry toolkit from NVIDIA; rules are readable (Colang) |
| **Groq (gpt-oss-120b / 20b)** | LLM | Very fast inference, free tier |
| **Portkey** | LLM gateway | Retries, fallback model, caching and logs without writing that code |
| **Logfire / LangSmith** | Monitoring | See every step and its timing |
| **RAGAS** | Answer quality scores | Standard RAG evaluation tool (EACL 2024) |
| **JailbreakBench** | Safety test | Public benchmark (NeurIPS 2024) |
| **Streamlit** | Chat UI and eval dashboard | Quick Python dashboards |

---

## 9. How the parts run on the laptop

| Process | Port | Started by |
|---|---|---|
| FastAPI backend (+ showcase website) | 8000 | `start_demo.ps1` |
| Streamlit chat UI | 8501 | `start_demo.ps1` |
| Streamlit eval dashboard | 8502 | `start_demo.ps1 -Evals` |

- Only one backend can run at a time, because the local Qdrant database allows only one process.
- Everything runs on the laptop except the Groq LLM calls and Portkey, which need internet.

---

## 10. Design decisions your guide may ask about

**"Why is the guardrail outside the agent graph?"**
> "So a blocked message costs nothing. It never reaches the planner, the search or the main model. It also keeps the safety logic in one place, separate from the agent logic."

**"Why a planner? Why not always search?"**
> "Searching for 'my name is Saniya' wastes time and puts irrelevant chunks into the prompt. The planner saves calls and keeps answers clean. It routed all 15 test questions correctly."

**"Why retrieve 15 and keep 5?"**
> "15 gives a wide net so the right chunk is likely inside. 5 keeps the prompt short and focused. The reranker does the careful choosing."

**"Why label chunks as true or noisy?"**
> "So retrieval quality is measured exactly, with no LLM judge. For every search, I can count how many chunks came from the real documents."

**"Why a gateway? Why not call Groq directly?"**
> "Free-tier rate limits are the biggest risk. The gateway retries and switches models automatically, and logs every call. And if the gateway itself fails, the app still calls Groq directly."

**"What are the limits of this design?"**
> "Memory is in RAM, so it is lost on restart. A database checkpointer would fix that.
> Local Qdrant allows one process, so it is for a demo, not for many users. Qdrant Cloud fixes that with one setting.
> The harm classifier adds one LLM call to every clean message, and it blocks many borderline safe prompts (38%).
> The reranker gave no gain on different-subject noise."
