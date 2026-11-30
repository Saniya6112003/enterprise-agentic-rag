import logfire
from portkey_ai import Portkey, createHeaders, PORTKEY_GATEWAY_URL
from langchain_openai import ChatOpenAI
from langchain_groq import ChatGroq

from app.config import settings


# Production gateway config — saved on Portkey's dashboard as "rag-app-fallback-config"
# (slug below) because this workspace has block_inline_config enabled, so an inline
# dict config is rejected with a 400 inline_config_blocked error:
#   - Fallback: primary @rag/<GROQ_MODEL> → @brag/<GROQ_FALLBACK_MODEL> on failure
#   - Cache: semantic mode (requires Portkey Enterprise — silently falls back to simple on free/starter)
#   - Retry: 2 attempts on rate limit / server error before triggering the fallback target
GATEWAY_CONFIG = "pc-rag-ap-21d6e9"

# gpt-oss models reason before answering, and hidden reasoning tokens count toward
# Groq's per-minute and per-day token caps. Routing only needs "low"; the
# Responder keeps "medium" — at "low" it refused answers that were present in
# the retrieved context under the strict grounding prompt.
PLANNER_REASONING_EFFORT = "low"
RESPONDER_REASONING_EFFORT = "medium"

portkey_client = Portkey(
    api_key=settings.PORTKEY_API_KEY,
    config=GATEWAY_CONFIG
)

# Last-resort path if the Portkey gateway itself is unreachable or misconfigured:
# call Groq directly so a gateway outage degrades to "no cache/fallback routing"
# instead of taking the whole app offline.
def _direct_groq(reasoning_effort: str) -> ChatGroq:
    return ChatGroq(
        api_key=settings.GROQ_API_KEY,
        model=settings.GROQ_MODEL,
        temperature=0.1,
        max_retries=6,  # ride out per-minute 429s rather than failing the request
        reasoning_effort=reasoning_effort,
    )


_direct_planner = _direct_groq(PLANNER_REASONING_EFFORT)
_direct_responder = _direct_groq(RESPONDER_REASONING_EFFORT)


def get_langchain_llm(feature: str = "rag"):
    """
    Returns a Portkey-backed ChatOpenAI — a drop-in for ChatGroq in LangChain nodes —
    with a direct-Groq fallback if the gateway call fails.

    Why ChatOpenAI and not ChatGroq:
      Portkey is a proxy. It exposes an OpenAI-compatible endpoint at PORTKEY_GATEWAY_URL.
      ChatGroq is hardwired to Groq's API and does not support routing through a proxy.
      ChatOpenAI supports base_url (points at Portkey) and default_headers (passes Portkey
      auth + config). The @rag/model-name format is Portkey-specific — Groq's own client
      does not understand it. You are still using Groq models; Portkey is just in the middle.
    """
    portkey_llm = ChatOpenAI(
        api_key=settings.PORTKEY_API_KEY,
        base_url=PORTKEY_GATEWAY_URL,
        model=f"@{settings.GROQ_SLUG}/{settings.GROQ_MODEL}",
        temperature=0,
        max_retries=1,
        reasoning_effort=PLANNER_REASONING_EFFORT,
        default_headers=createHeaders(
            api_key=settings.PORTKEY_API_KEY,
            config=GATEWAY_CONFIG,
            metadata={
                "feature": feature,
                "_user": "rag-system",
                "environment": "production"
            }
        )
    )
    return portkey_llm.with_fallbacks([_direct_planner])


def extract_cache_status(response) -> str:
    """
    Pull x-portkey-cache-status from the Portkey native client response headers.
    Tries multiple attribute paths defensively — returns 'MISS' if not found.
    """
    for attr in ("_raw_response", "_response", "_http_response"):
        raw = getattr(response, attr, None)
        if raw is not None:
            status = getattr(raw, "headers", {}).get("x-portkey-cache-status", "")
            if status:
                return status.upper()
    return "MISS"


def generate(prompt: str, temperature: float = 0.1) -> tuple[str, str, str]:
    """
    Single generation call through the gateway.

    Returns (content, cache_status, route) where route is "portkey" or "direct-groq".
    Falls back to calling Groq directly if the Portkey call fails for any reason.
    """
    try:
        response = portkey_client.chat.completions.create(
            messages=[{"role": "user", "content": prompt}],
            temperature=temperature,
            reasoning_effort=RESPONDER_REASONING_EFFORT,
        )
        return response.choices[0].message.content, extract_cache_status(response), "portkey"
    except Exception as e:
        logfire.warning(f"⚠️ Portkey gateway call failed, falling back to direct Groq: {e}")
        content = _direct_responder.invoke(prompt).content
        return content, "MISS", "direct-groq"
