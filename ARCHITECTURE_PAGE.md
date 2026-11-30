# Website Page 2 — Architecture: full explanation

Open **http://localhost:8000/showcase** and press **2**.
Page title: **"An agent that decides before it searches."**

---

## What is on this page

The page has **three parts**:

```
┌───────────────────────────────┬──────────────────────────────┐
│  (A) DIAGRAM                  │  (B) DETAIL PANEL            │
│  9 boxes you can click        │  Shows the box you clicked:  │
│                               │   - what it does             │
│  User question                │   - "Built with" (tech)      │
│       ↓                       │   - "Code" (file name)       │
│  Guardrails                   │   - 1–2 key facts            │
│       ↓                       │                              │
│  Planner                      │                              │
│    ↙          ↘               │                              │
│ Conversational  Technical     │                              │
│ [Memory]     [Vector search]  │                              │
│                   ↓           │                              │
│              [Reranker]       │                              │
│    ↘          ↙               │                              │
│  Responder                    │                              │
│       ↓                       │                              │
│  Answer + trace               │                              │
│                               │                              │
│  (side box) Portkey gateway   │                              │
└───────────────────────────────┴──────────────────────────────┘
┌──────────────────────────────────────────────────────────────┐
│  (C) COMPILED LANGGRAPH — a picture made live from the code  │
└──────────────────────────────────────────────────────────────┘
```

When the page opens, the **Planner** box is selected by default.
Click any box, and the right panel changes to explain that box.

---

## The main idea of the page (say this first)

> "A normal RAG system searches the documents for **every** message, even 'hello'.
> My system is an **agent**: it first **decides** whether a search is needed.
> That is why the diagram splits into two paths after the Planner:
> a **Conversational** path that uses memory, and a **Technical** path that searches the documents.
> Both paths end at the Responder, which writes the answer."

---

## (A) The 9 boxes — one by one

Go top to bottom. For each box: **what the website shows**, **simple meaning**, and **what to say**.

---

### Box 1 — User question
*Small text on the box: "Chat UI or API call"*

**Website panel says:** A question arrives at the FastAPI endpoint `POST /query` with a thread ID, so each conversation keeps its own memory.
**Built with:** FastAPI · **Code:** `app/main.py`

**Simple meaning:**
This is the starting point. The user types a question in the chat UI or this website. The question is sent to the backend with two things: the **question text**, and a **thread ID**. The thread ID is like a conversation number.

**Say:**
> "Every question comes into one FastAPI endpoint, `/query`.
> The chat UI, this website and my evaluation scripts all use the same endpoint.
> Each question carries a thread ID. Two users get two thread IDs, so their memories never mix."

---

### Box 2 — Guardrails
*Small text: "3 layers, before any agent work"*

**Website panel says:** Blocks off-topic, jailbreak and harmful messages, and answers greetings directly. A blocked message never reaches retrieval or the main model.
**Built with:** NeMo Guardrails (Colang) + keyword fallback + LLM harm classifier · **Code:** `app/guardrails/rails.py`

**Simple meaning:**
This is the security gate. Every message must pass it first. It has three checks:
1. **NeMo Guardrails:** compares the message to example sentences (greetings, off-topic, jailbreak) using embeddings. No AI call, so it is fast.
2. **Keyword check:** a backup that looks for known bad phrases word for word.
3. **Harm classifier:** an AI model (gpt-oss-120b) reads the message and says HARMFUL or SAFE.

If any check blocks it, the user gets a refusal, and nothing else runs.

**Say:**
> "Guardrails sit **before** the agent. If a message is blocked, it never reaches the search or the main model.
> So an attack costs almost nothing.
> Greetings are also answered here directly, so 'hello' needs no search at all.
> On JailbreakBench, this blocked 98% of harmful prompts."

---

### Box 3 — Planner
*Small text: "Decides whether to search"* · **This box is selected when the page opens.**

**Website panel says:** An LLM classifies the message as conversational (answer from memory) or technical. For technical questions it also rewrites the question into a better search query.
**Built with:** LangGraph node · gpt-oss-120b (low reasoning) via Portkey · **Code:** `app/agents/nodes/planner.py`

**Simple meaning:**
This is the **brain** of the agent. It reads the chat history and the new message, and makes one decision:
- **Conversational** → small talk, or something already in the chat history ("my name is Saniya", "what is my name?"). No search needed.
- **Technical** → a real IT question. It also **rewrites** the question into a better search query.

**Say:**
> "This is what makes the system **agentic**. The planner is an LLM that makes a decision.
> If I say 'my name is Saniya', it chooses Conversational and skips the search.
> If I ask a Kubernetes question, it chooses Technical and rewrites my question into a better search query.
> Skipping the search for small talk saves time and tokens.
> On my 15 test questions, it chose the correct path every time — tool correctness 1.00."

**If asked "why 'low reasoning'?":**
> "gpt-oss is a reasoning model. Its hidden thinking uses tokens, and the free tier has a token limit. A yes/no routing decision doesn't need deep thinking, so low reasoning is enough."

---

### The fork — "Conversational" and "Technical" labels

**Simple meaning:**
The two columns under the Planner are the two possible paths. Only **one** path runs for each question.
In the code, this is a **conditional edge**: a small function reads the planner's decision and picks the next box.

**Say:**
> "Here the graph branches. The left lane is for conversation, the right lane is for technical questions. Only one runs."

---

### Box 4 — Conversation memory (left lane, "Conversational")
*Small text: "Answer from history"*

**Website panel says:** Conversational messages are answered from the thread's message history, with no document search.
**Built with:** LangGraph MemorySaver checkpointer · **Code:** `app/agents/graph.py`

**Simple meaning:**
LangGraph saves the full chat after every question, under the thread ID. That saving tool is called **MemorySaver**. When the next question comes in the same thread, the old messages are loaded back. So the assistant remembers what you said before.

**Say:**
> "When the planner chooses Conversational, the answer comes from memory.
> LangGraph's MemorySaver stores the history for each thread.
> That's how it remembers my name and my last question in the demo.
> Each thread ID is a separate memory."

**If asked "where is memory stored?":**
> "In RAM, in the backend process. It is cleared on restart. For production I would use a database checkpointer, which LangGraph also supports."

---

### Box 5 — Vector search (right lane, "Technical")
*Small text: "Top 15 from Qdrant"*

**Website panel says:** Embeds the rewritten query and takes the 15 nearest chunks from the Qdrant vector store. Each chunk carries its source file and a true/noisy label set at ingestion.
**Built with:** Qdrant · 768-dim all-mpnet-base-v2 embeddings · **Code:** `app/services/retrieval/qdrant_service.py`
**Key facts:** The index holds 3,485 chunks; only 2.3% are real documentation. Labels make retrieval quality visible in every answer.

**Simple meaning:**
- The search query is turned into **768 numbers** (an embedding). Text with similar meaning gets similar numbers.
- **Qdrant** is a database that quickly finds the stored chunks whose numbers are closest to the query.
- It returns the **15 closest chunks**.
- Every chunk was labelled **true** (real docs) or **noisy** (junk) when it was loaded. So we can count how many real chunks came back.

**Say:**
> "For technical questions, the rewritten query is turned into a vector, and Qdrant returns the 15 closest chunks.
> The database has 3,485 chunks, and only 2.3% are real documentation. The rest is noise I added on purpose.
> Every chunk carries a true or noisy label, so for every answer I can show exactly how much noise came back."

**If asked "why 15?":**
> "15 is a wide net, so the right chunk is very likely inside. Then the reranker picks the best 5 from it."

---

### Box 6 — Reranker (right lane, under Vector search)
*Small text: "Keeps the best 5"*

**Website panel says:** A cross-encoder rescores the 15 candidates against the question and keeps the 5 most relevant, with their scores.
**Built with:** FlashRank · ms-marco-TinyBERT-L-2-v2 cross-encoder (local ONNX, CPU) · **Code:** `app/services/retrieval/ranking_service.py`
**Key fact:** Measured honestly: no extra gain on this corpus, because vector search already filters the off-domain noise.

**Simple meaning:**
- Vector search is **fast but rough**. It compares the question and the chunk separately.
- The reranker is **slow but careful**. It reads the question and the chunk **together** and gives a relevance score. This kind of model is called a **cross-encoder**.
- It is too slow to run on all 3,485 chunks, so it runs only on the 15 candidates and keeps the **best 5**.
- It runs on the laptop's CPU (ONNX format), with no internet.

**Say:**
> "Vector search is fast but rough. The reranker is a cross-encoder: it reads the question and each chunk together, which is more accurate.
> Because it is slow, I only use it on the 15 candidates, and keep the best 5.
> I measured its effect honestly. On my data it gave no extra gain, because vector search already gets 100% real chunks in the top 5.
> My noise is from a different subject, so it is easy to separate. Testing with same-subject noise is the next step."

---

### The merge line

**Simple meaning:** Both lanes join again. Whichever path ran, the result goes to the Responder.

---

### Box 7 — Responder
*Small text: "Grounded answer"*

**Website panel says:** Writes the answer using only the retrieved chunks (or memory). If the chunks don't contain the answer, it says so instead of guessing.
**Built with:** gpt-oss-120b (medium reasoning) via Portkey, direct-Groq fallback · **Code:** `app/agents/nodes/responder.py`
**Key facts:** Faithfulness 0.88: answers stick to their sources. Each answer reports which gateway route served it.

**Simple meaning:**
This is the box that **writes the answer**. It uses a strict instruction:
"Answer **only** from these 5 chunks. If they don't contain the answer, say the documentation doesn't cover it. Don't invent commands."
This is called **grounding**: the answer is tied to the documents, not made up.

**Say:**
> "The responder writes the final answer, using only the 5 chunks.
> Its prompt says: if the chunks don't answer the question, say so, and don't invent anything.
> That's why, in the demo, the BGP router question gets 'the docs don't cover this' instead of a made-up answer.
> RAGAS faithfulness is 0.88, meaning the answers stick to their sources."

**If asked "why medium reasoning here but low in the planner?":**
> "At low reasoning, the responder sometimes refused to answer even when the answer was in the chunks. Medium fixed that. The planner only makes a simple choice, so low is enough there."

---

### Box 8 — Answer + trace
*Small text: "With sources and steps"*

**Website panel says:** The response includes the answer, the agent's steps, and metadata for each chunk used (file, true/noisy label, vector and rerank scores).
**Built with:** JSON response · **Code:** `app/main.py`

**Simple meaning:**
The backend doesn't just send back the answer. It also sends:
- the **steps** the agent took (e.g. "Intent: Technical", "True-data chunks: 15/15 → 5/5", "Gateway: Portkey")
- the **chunks** it used, with file name, true/noisy label and both scores.

This is called a **trace**. It makes the system **transparent**: you can see why it answered the way it did.

**Say:**
> "Every answer comes with its trace: the steps, and the exact chunks it used with their file names and scores.
> So the answer can be checked. Everything you see in the live demo comes from this response."

---

### Box 9 — Portkey gateway (the side box)
*Small text: "Retries + fallback model"*
*The line under the diagram says: "The planner and responder call the LLM through the Portkey gateway."*

**Website panel says:** Every LLM call goes through a saved Portkey config: retry on 429/503, fall back from gpt-oss-120b to gpt-oss-20b, response caching and logging.
**Built with:** Portkey AI gateway · Groq · **Code:** `app/gateway/client.py`
**Key facts:** If Portkey itself fails, the app calls Groq directly. Model names live in .env, not code.

**Simple meaning:**
This box is **on the side** because it is not a step in the flow. It is a **service** that the Planner and Responder use whenever they call the AI model.
Portkey sits between my app and Groq (the company that runs the model). It:
1. **Retries** when Groq says "too many requests" (error 429) or "server busy" (error 503)
2. **Falls back** to the smaller model (gpt-oss-20b) if the big one keeps failing
3. **Caches** answers and **logs** every call

And if Portkey itself is down, the app skips it and calls Groq directly.

**Say:**
> "This box is on the side because it's not a step. It's the path every LLM call takes.
> I use the Groq free tier, which has strict rate limits. The gateway retries, switches to a backup model, and logs every call.
> If the gateway itself is down, the app calls Groq directly, so the user never sees an error.
> All model names are in the settings file, so swapping a model needs no code change."

---

## (C) The Compiled LangGraph picture (bottom of the page)

**What it is:**
This picture is **not drawn by hand**. When the page opens, it asks the backend for `/graph`.
The backend takes the **real, compiled agent** from the code and draws it.
So if the code changes, the picture changes too. It always matches the code.

**What you will see in the picture:**

```
        __start__
            │
         planner
         ┆      ┆        ← dotted lines = conditional (the planner decides)
         ┆      ┆
    retriever   ┆
         │      ┆
         ▼      ▼
        responder         ← solid lines = always happens
            │
         __end__
```

| Part of the picture | Meaning |
|---|---|
| `__start__` | Where the agent begins |
| `planner` | Box 3 |
| `retriever` | Boxes 5 + 6 together (vector search **and** reranking happen inside this one node) |
| `responder` | Box 7 |
| `__end__` | The agent is finished |
| **Dotted lines** | Conditional edges: only one is taken, chosen by the planner |
| **Solid lines** | Normal edges: always followed |

**Two questions your guide may ask about the picture:**

**"Why are Guardrails not in this picture?"**
> "Guardrails run **before** the agent, in the FastAPI endpoint. Only messages that pass the guardrails start the graph. That way, a blocked message costs nothing."

**"Why is there no Memory box?"**
> "Memory is not a step. It is attached to the whole graph through MemorySaver. It saves the state after every run. In the conversational case, the planner goes straight to the responder, which answers from the saved history. That's the dotted line from planner to responder."

**If the picture does not load:** it needs internet to draw (it uses an online Mermaid renderer). The page then shows a message, and the diagram above shows the same flow.
Button **"Open full size"** opens the picture in a new tab.

---

## Difference between the two diagrams (good point to make)

| Top diagram (A) | Bottom picture (C) |
|---|---|
| Made by me for **explaining** | Made **automatically from the code** |
| Shows the whole system: guardrails, gateway, memory, answer | Shows only the LangGraph agent: 3 nodes |
| Vector search and reranker are separate boxes | Both are inside one `retriever` node |
| Clickable, with code file names | A picture only |

**Say:**
> "The top diagram is for explanation. It shows the whole system.
> The bottom picture is generated from the compiled code, to prove the agent really has this structure."

---

## 2-minute walkthrough script for this page

> "This page shows how the system works. The title is 'An agent that decides before it searches.'
>
> *(point at User question)* A question comes in through one FastAPI endpoint, with a thread ID for memory.
>
> *(click Guardrails)* First, it passes three safety layers. If it's blocked, nothing else runs.
>
> *(click Planner)* Then the planner, an LLM, decides: is this conversation or a technical question?
>
> *(point at the left lane)* For conversation, it answers from memory, with no search.
>
> *(click Vector search)* For technical questions, it searches Qdrant and takes 15 chunks, out of a database that is 97% noise.
>
> *(click Reranker)* Then a cross-encoder reranker keeps the best 5.
>
> *(click Responder)* The responder writes the answer only from those 5 chunks. If they don't answer the question, it says so.
>
> *(click Answer + trace)* The answer comes back with the steps and the exact sources, so it can be checked.
>
> *(click Portkey gateway)* Every LLM call goes through the Portkey gateway, which retries and switches to a backup model if Groq fails.
>
> *(scroll down)* And this picture at the bottom is generated live from the compiled LangGraph code, so it always matches the real system."
