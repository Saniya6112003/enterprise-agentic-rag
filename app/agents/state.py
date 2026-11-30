from typing import TypedDict, List, Annotated
import operator


class AgentState(TypedDict):
    # Using Annotated with operator.add ensures that messages 
    # are appended to the history rather than replaced.
    messages: Annotated[List[dict], operator.add]
    current_query: str
    documents: List[str]
    sources_meta: List[dict]   # per-chunk source file + true/noisy label, aligned with documents
    plan: List[str]
    status: str
    final_answer: str
