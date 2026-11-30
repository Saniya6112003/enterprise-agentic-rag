import logfire
from app.agents.state import AgentState
from app.services.retrieval.qdrant_service import search_enterprise_knowledge
from app.services.retrieval.ranking_service import rerank_with_scores


def _true_count(results: list[dict]) -> int:
    return sum(1 for r in results if r.get("source_type") == "true")


def retrieve_node(state: AgentState):
    """
    Performs vector search and semantic reranking for technical queries.
    """
    query = state["current_query"]

    # Standard Retrieval Logic
    with logfire.span("🔍 Knowledge Retrieval"):
        logfire.info(f"Searching Qdrant for: {query}")
        raw_results = search_enterprise_knowledge(query, limit=15)
        logfire.info(f"Retrieved {len(raw_results)} candidates from Vector DB")

        doc_contents = [doc['content'] for doc in raw_results]

        with logfire.span("⚖️ Semantic Reranking"):
            ranked = rerank_with_scores(query, doc_contents, top_n=5)
            logfire.info("Reranking complete. Kept top 5 most relevant chunks.")

        kept = [raw_results[i] for i, _ in ranked]
        formatted_docs = [f"CONTENT: {doc['content']}" for doc in kept]
        sources_meta = [
            {
                "source": doc["source"],
                "source_type": doc["source_type"],
                "vector_score": round(doc["score"], 4),
                "rerank_score": round(score, 4),
            }
            for doc, (_, score) in zip(kept, ranked)
        ]

        # Labels stored at ingestion time (DATA/true_data vs DATA/noisy_data) let us
        # show how much noise the reranker actually removed for this query.
        noise_step = (
            f"True-data chunks: {_true_count(raw_results)}/{len(raw_results)} before rerank "
            f"→ {_true_count(kept)}/{len(kept)} after rerank"
        )
        logfire.info(noise_step)

    return {
        "documents": formatted_docs,
        "sources_meta": sources_meta,
        "status": f"Found technical context.",
        "plan": state["plan"] + ["Context Retrieved", noise_step]
    }
