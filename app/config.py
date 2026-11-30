import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

class Settings:
    # --- GEMINI EMBEDDINGS ---
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
    # "gemini" (default): Gemini embeddings, falling back to local if Gemini is unreachable.
    # "local": always use the local sentence-transformers model (no API quota, works offline).
    # Each provider has its own vector size, so pair it with its own QDRANT_COLLECTION.
    EMBEDDING_PROVIDER = os.getenv("EMBEDDING_PROVIDER", "gemini").lower()

    # --- VECTOR DB (QDRANT) ---
    QDRANT_URL = os.getenv("QDRANT_CLUSTER_ENDPOINT")
    QDRANT_API_KEY = os.getenv("QDRANT_API_KEY")
    QDRANT_COLLECTION = os.getenv("QDRANT_COLLECTION", "enterprise_rag")
    # Optional: path to an embedded on-disk Qdrant store. When set, it is used
    # instead of Qdrant Cloud (same client API, no server or network needed).
    QDRANT_LOCAL_PATH = os.getenv("QDRANT_LOCAL_PATH")

    # --- REASONING ENGINE (GROQ) ---
    GROQ_API_KEY = os.getenv("GROQ_API_KEY")
    GROQ_FALLBACK_API_KEY = os.getenv("GROQ_FALLBACK_API_KEY")
    # Groq retired the Llama 3.3 70B / 3.1 8B models originally used here, so the
    # model names are env-configurable instead of hardcoded.
    GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")            # primary reasoning model
    GROQ_FALLBACK_MODEL = os.getenv("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b")
    GUARD_MODEL = os.getenv("GUARD_MODEL", "openai/gpt-oss-20b")          # fast NeMo intent classifier

    # --- LLM GATEWAY (PORTKEY) ---
    PORTKEY_API_KEY = os.getenv("PORTKEY_API_KEY")
    GROQ_SLUG =  "rag"     # primary: @rag/<GROQ_MODEL>
    GROQ_SLUG_2 = "brag"  # fallback: @brag/<GROQ_FALLBACK_MODEL>

    
    # --- OBSERVABILITY ---
    LANGSMITH_TRACING = os.getenv("LANGSMITH_TRACING", "true")
    LANGSMITH_API_KEY = os.getenv("LANGSMITH_API_KEY")
    LANGSMITH_PROJECT = os.getenv("LANGSMITH_PROJECT", "rag_scale_test")
    LANGSMITH_ENDPOINT = os.getenv("LANGSMITH_ENDPOINT", "https://api.smith.langchain.com")

# Apply LangChain environment variables for automatic tracing.
# Tracing is only switched on when an API key is present — with tracing on and no
# key, every LLM call floods the console with LangSmith 401 errors.
_tracing = "true" if (os.getenv("LANGSMITH_API_KEY") and os.getenv("LANGSMITH_TRACING", "true").lower() == "true") else "false"
os.environ["LANGSMITH_TRACING"] = _tracing
os.environ["LANGCHAIN_TRACING_V2"] = _tracing
os.environ["LANGCHAIN_API_KEY"] = os.getenv("LANGSMITH_API_KEY", "")
os.environ["LANGCHAIN_PROJECT"] = os.getenv("LANGSMITH_PROJECT", "rag_scale_test")
os.environ["LANGCHAIN_ENDPOINT"] = os.getenv("LANGSMITH_ENDPOINT", "https://api.smith.langchain.com")

settings = Settings()
