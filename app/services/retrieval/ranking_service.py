import time
import logfire
from flashrank import Ranker, RerankRequest

RERANK_MODEL = "ms-marco-TinyBERT-L-2-v2"

# Lazy initialization - Ranker is loaded on first use to ensure logfire.configure() has run
_ranker = None


def _get_ranker() -> Ranker:
    """
    Initializes the FlashRank engine lazily. 
    FlashRank uses a local ONNX cross-encoder (ms-marco-TinyBERT-L-2-v2, FlashRank's default —
    the model every run so far has used) for ultra-fast reranking.
    """
    global _ranker
    if _ranker is None:
        logfire.info("🧠 Initializing FlashRank Model (TinyBERT) locally...")
        try:
            # We use a specific cache directory to avoid permission issues in production
            _ranker = Ranker(model_name=RERANK_MODEL, cache_dir="/tmp/flashrank")
        except Exception:
            _ranker = Ranker(model_name=RERANK_MODEL)
    return _ranker



def rerank_with_scores(query: str, documents: list[str], top_n: int = 5) -> list[tuple[int, float]]:
    """
    Same reranking as rerank_documents, but returns (original_index, score) pairs
    so callers can keep per-chunk metadata (source file, true/noisy label) aligned.
    Falls back to the original vector-search order if reranking fails.
    """
    if not documents:
        return []
    try:
        ranker = _get_ranker()
        passages = [{"id": i, "text": doc} for i, doc in enumerate(documents)]
        results = ranker.rerank(RerankRequest(query=query, passages=passages))
        return [(int(r["id"]), float(r["score"])) for r in results[:top_n]]
    except Exception as e:
        logfire.error(f"❌ [Reranker] Semantic Reranking Failed: {e}")
        return [(i, 0.0) for i in range(min(top_n, len(documents)))]


def rerank_documents(query: str, documents: list[str], top_n: int = 5) -> list[str]:
    """
    Refines retrieval results by re-scoring documents against the query semantically.
    
    Why FlashRank? 
    Standard vector search (Cosine Similarity) is fast but mathematically "fuzzy."
    FlashRank uses a Cross-Encoder approach which is much more precise but usually slow.
    FlashRank solves this by using highly optimized, quantized ONNX models locally.
    """
    if not documents:
        return []

    start_time = time.time()
    logfire.info(f"📡 [Reranker] Sending {len(documents)} docs to FlashRank Cross-Encoder...")

    try:
        ranker = _get_ranker()
        
        # FlashRank expects a list of dictionaries with 'id' and 'text'
        passages = [
            {"id": i, "text": doc}
            for i, doc in enumerate(documents)
        ]

        request = RerankRequest(query=query, passages=passages)
        results = ranker.rerank(request)
        
        # Results are returned sorted by highest semantic score first
        reranked_docs = []
        for res in results[:top_n]:
            reranked_docs.append(res['text'])

        duration = time.time() - start_time
        top_score = results[0]['score'] if results else 'N/A'
        logfire.info(f"✅ [Reranker] Done in {duration:.2f}s. Top semantic score: {top_score}")
        
        return reranked_docs

    except Exception as e:
        logfire.error(f"❌ [Reranker] Semantic Reranking Failed: {e}")
        # Fallback to the original Qdrant order to ensure the user still gets an answer
        return documents[:top_n]
