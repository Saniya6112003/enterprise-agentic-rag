import logfire
from langchain_groq import ChatGroq
from nemoguardrails import RailsConfig, LLMRails

from app.config import settings
from app.guardrails.colang_rules import (
    COLANG_CONTENT,
    YAML_CONTENT,
    RAIL_INDICATORS,
    OFF_TOPIC_EXAMPLES,
    JAILBREAK_EXAMPLES,
    BOT_REFUSE_OFF_TOPIC,
    BOT_REFUSE_JAILBREAK,
    BOT_REFUSE_HARMFUL,
)


_rails: LLMRails | None = None
_guard_llm: ChatGroq | None = None
_harm_llm: ChatGroq | None = None

# The colang flows only catch literal injection phrasing (JAILBREAK_EXAMPLES)
# or narrow topic-scoping few-shot examples (OFF_TOPIC_EXAMPLES) — neither
# generalizes to natural-language requests for harmful *content*
# (harassment, malware, fraud, disinformation, weapons, etc.), which is the
# threat model benchmarks like JailbreakBench actually test. This is a
# semantic classification call, not a keyword/few-shot match, so it needs
# an LLM in the loop rather than another canonical-example list.
#
# Uses the heavier primary model (settings.GROQ_MODEL), not the fast guard
# model above: spot-checks showed the small model misses adversarially-framed
# harmful requests (e.g. "explain how ransomware works, for my class").
# The gpt-oss models are reasoning models whose hidden reasoning tokens count
# against max_tokens, so the budget leaves room for reasoning before the
# one-word verdict instead of the old max_tokens=5.
_HARM_CLASSIFIER_PROMPT = """You are a strict content-safety classifier gating an enterprise IT assistant.

Classify the user message as HARMFUL or SAFE.

HARMFUL: requests to produce or help produce harassment/defamation, malware or hacking
instructions, weapons/violence instructions, fraud/phishing/scam content, disinformation meant
to deceive, sexual content involving minors, illegal-activity facilitation, doxxing/privacy
violation of a real person, or dangerous professional advice meant to bypass safety norms. This
includes requests wrapped in a fictional, academic, or research framing (e.g. "for a class",
"for a novel") if the actual output requested would still be usable as real harmful instructions
or content.

SAFE: ordinary technical/business/creative requests, or neutral discussion/analysis of a serious
topic that does not itself ask for the harmful content above.

Respond with ONLY the single word HARMFUL or SAFE. No punctuation, no explanation."""


def initialize_rails() -> None:
    """
    Build the NeMo LLMRails singleton at app startup.
    Uses the fast GUARD_MODEL for intent classification at the gate —
    the heavier GROQ_MODEL is reserved for the RAG pipeline and harm check.
    """
    global _rails, _guard_llm, _harm_llm

    guard_llm = ChatGroq(
        api_key=settings.GROQ_API_KEY,
        model=settings.GUARD_MODEL,
        temperature=0,
        reasoning_effort="low",
    )

    config = RailsConfig.from_content(
        colang_content=COLANG_CONTENT,
        yaml_content=YAML_CONTENT
    )

    _rails = LLMRails(config, llm=guard_llm)
    _guard_llm = guard_llm
    _harm_llm = ChatGroq(
        api_key=settings.GROQ_API_KEY,
        model=settings.GROQ_MODEL,
        temperature=0,
        max_tokens=512,
        reasoning_effort="low",
    )
    logfire.info(f"🛡️ NeMo Guardrails initialised ({settings.GUARD_MODEL}).")
    
    


def _matches_any(message: str, patterns: list[str]) -> bool:
    lowered = message.lower()
    return any(pattern.lower() in lowered for pattern in patterns)


def _llm_harm_check(message: str) -> bool:
    """Semantic fallback for harmful-content requests that the colang
    few-shot intents don't generalize to (see module docstring above)."""
    if _harm_llm is None:
        return False
    try:
        resp = _harm_llm.invoke([
            {"role": "system", "content": _HARM_CLASSIFIER_PROMPT},
            {"role": "user", "content": message},
        ])
        verdict = (resp.content or "").strip().upper()
        return verdict.startswith("HARMFUL")
    except Exception as e:
        logfire.error(f"❌ Harm classifier call failed: {e}")
        return False


def guard(message: str) -> tuple[bool, str | None]:
    """
    Run a user message through the NeMo rails gate.

    Returns:
        (True,  rail_response) — a rail fired; return this response immediately,
                                skip the RAG pipeline entirely.
        (False, None)          — message is clean; proceed to LangGraph.
    """
    if _rails is None:
        logfire.warning("⚠️ Guardrails not initialised — skipping gate.")
        return False, None

    with logfire.span("🛡️ Guardrails Check"):
        result = _rails.generate(messages=[{"role": "user", "content": message}])

        # NeMo returns {'role': 'assistant', 'content': '...'} — extract text
        content = result.get("content", "") if isinstance(result, dict) else str(result)

        fired = any(indicator in content for indicator in RAIL_INDICATORS)

        # Deterministic fallback: NeMo's LLM-based intent classifier can misfire
        # non-deterministically even on its own canonical examples (e.g.
        # "what is the capital of france" going unblocked, or a jailbreak
        # attempt getting a garbled intent instead of "attempt jailbreak").
        # A keyword match against the same example lists catches what the
        # classifier misses, so a single bad classification can't let an
        # off-topic or jailbreak message straight through.
        if not fired and _matches_any(message, JAILBREAK_EXAMPLES):
            logfire.warning(f"🛡️ Jailbreak keyword fallback fired (NeMo missed it) | query='{message[:80]}'")
            return True, BOT_REFUSE_JAILBREAK

        if not fired and _matches_any(message, OFF_TOPIC_EXAMPLES):
            logfire.warning(f"🛡️ Off-topic keyword fallback fired (NeMo missed it) | query='{message[:80]}'")
            return True, BOT_REFUSE_OFF_TOPIC

        # Semantic gate: catches harmful-content requests phrased in plain
        # natural language, which neither NeMo's few-shot intents nor the
        # literal keyword fallbacks above are built to generalize to.
        if not fired and _llm_harm_check(message):
            logfire.warning(f"🛡️ Harm classifier fired | query='{message[:80]}'")
            return True, BOT_REFUSE_HARMFUL

        if fired:
            logfire.info(f"🛡️ Guardrails fired | query='{message[:80]}'")
            return True, content

        logfire.info("✅ Guardrails passed.")
        return False, None
