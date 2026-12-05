from __future__ import annotations

from pathlib import Path

from .citations import answer_with_citations
from .llm import DeepSeekClient
from .memory25 import resolve_question, update_memory


def answer_turn(
    question: str,
    history: list[dict[str, str]],
    memory: dict[str, object],
    model,
    client: DeepSeekClient,
    index_path: Path,
    strategy: str = "structural",
    top_k: int = 5,
    mode: str = "hybrid",
    reranker=None,
) -> dict[str, object]:
    updated_memory, memory_trace = update_memory(client, memory, question, history)
    resolved, resolve_trace = resolve_question(client, question, history, updated_memory)
    result = answer_with_citations(
        resolved,
        use_rag=True,
        strategy=strategy,
        top_k=top_k,
        model=model,
        client=client,
        index_path=index_path,
        mode=mode,
        reranker=reranker,
        history=history,
    )
    result["originalQuestion"] = question
    result["resolvedQuestion"] = resolved
    result["memory"] = updated_memory
    result["memoryTrace"] = memory_trace
    result["resolveTrace"] = resolve_trace
    return result
