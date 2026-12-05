from __future__ import annotations

import json
from pathlib import Path

from .config import ROOT
from .embeddings import load_model
from .engine25 import answer_turn
from .llm import DeepSeekClient
from .memory25 import empty_memory
from .rag import search_mode

SCENARIOS = ROOT / "eval" / "scenarios25.json"
INDEX = ROOT / "data" / "index_structural.sqlite"
REPORTS = ROOT / "reports"
TOP_K = 5


def hit(items: list[dict[str, object]], expected_source: str, facts: list[str]) -> bool:
    return all(
        any(
            item.get("source") == expected_source and fact.lower() in str(item.get("content", "")).lower()
            for item in items
        )
        for fact in facts
    )


def main() -> None:
    scenarios = json.loads(SCENARIOS.read_text(encoding="utf-8"))
    model = load_model()
    client = DeepSeekClient()
    if not client.configured:
        raise SystemExit("Нет API-ключа DeepSeek")

    results = []
    for scenario in scenarios:
        print(f"\n=== {scenario['id']} ===")
        history: list[dict[str, str]] = []
        memory = empty_memory()
        messages = []
        for number, message in enumerate(scenario["messages"], start=1):
            text = message["text"]
            print(f"[{number}/{len(scenario['messages'])}] {text}", flush=True)
            memory_before = memory
            try:
                result = answer_turn(
                    text,
                    history,
                    memory,
                    model,
                    client,
                    INDEX,
                    top_k=TOP_K,
                )
            except Exception as exc:
                print(f"  ERROR: {exc}", flush=True)
                result = {
                    "answer": "",
                    "resolvedQuestion": text,
                    "insufficient": True,
                    "citations": [],
                    "memory": memory,
                    "retrieval": None,
                    "error": str(exc),
                }
            memory = result.get("memory", memory)
            answer = str(result.get("answer", ""))
            resolved = str(result.get("resolvedQuestion", text))
            citations = result.get("citations", [])
            retrieval_after = (result.get("retrieval") or {}).get("after", [])
            row = {
                "number": number,
                "text": text,
                "resolved": resolved,
                "answer": answer,
                "insufficient": result.get("insufficient", False),
                "sources": [
                    {"source": citation.get("source"), "section": citation.get("section")}
                    for citation in citations
                ],
                "citations": citations,
                "memoryBefore": memory_before,
                "memoryAfter": result.get("memory", memory),
                "memoryUpdate": result.get("memoryTrace"),
                "retrieval": result.get("retrieval"),
                "request": result.get("request"),
                "response": result.get("response"),
            }
            if message.get("expected_source"):
                original = search_mode(
                    INDEX, model, text, mode="hybrid", top_k=TOP_K, top_n=20, threshold=-2.0
                )
                original_items = original["after"]
                resolved_items = retrieval_after
                row.update(
                    {
                        "expectedSource": message["expected_source"],
                        "expectedFacts": message["expected_facts"],
                        "originalHit": hit(
                            [
                                {"source": item.source, "content": item.content}
                                for item in original_items
                            ],
                            message["expected_source"],
                            message["expected_facts"],
                        ),
                        "resolvedHit": hit(
                            resolved_items,
                            message["expected_source"],
                            message["expected_facts"],
                        ),
                        "originalQuery": text,
                        "resolvedQuery": resolved,
                    }
                )
            messages.append(row)
            history.append({"role": "user", "content": text})
            history.append({"role": "assistant", "content": answer})
        results.append(
            {
                "id": scenario["id"],
                "title": scenario.get("title", scenario["id"]),
                "goal": scenario["goal"],
                "memory": memory,
                "messages": messages,
            }
        )

    all_marked = [m for scenario in results for m in scenario["messages"] if m.get("expectedSource")]
    summary = {
        "scenarios": len(results),
        "messages": sum(len(scenario["messages"]) for scenario in results),
        "incompleteQuestions": len(all_marked),
        "originalHits": sum(1 for m in all_marked if m.get("originalHit")),
        "resolvedHits": sum(1 for m in all_marked if m.get("resolvedHit")),
        "answersWithSources": sum(
            1 for m in all_marked if m.get("sources")
        ),
        "goalsKept": sum(1 for scenario in results if scenario["memory"].get("goal")),
    }
    REPORTS.mkdir(parents=True, exist_ok=True)
    (REPORTS / "day25_scenarios.json").write_text(
        json.dumps({"summary": summary, "scenarios": results}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    write_markdown(summary, results)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def write_markdown(summary: dict[str, int], scenarios: list[dict[str, object]]) -> None:
    lines = [
        "# Day 25: RAG-чат с памятью",
        "",
        "## Итоги",
        "",
        f"- Сценариев: **{summary['scenarios']}**",
        f"- Сообщений: **{summary['messages']}**",
        f"- Неполных вопросов: **{summary['incompleteQuestions']}**",
        f"- Hit по исходной фразе: **{summary['originalHits']}/{summary['incompleteQuestions']}**",
        f"- Hit после восстановления: **{summary['resolvedHits']}/{summary['incompleteQuestions']}**",
        f"- Ответов с источниками: **{summary['answersWithSources']}/{summary['incompleteQuestions']}**",
        f"- Цель сохранена: **{summary['goalsKept']}/{summary['scenarios']}**",
        "",
        "## Сценарии",
        "",
    ]
    for scenario in scenarios:
        lines.extend([f"### {scenario.get('title', scenario['id'])}. Цель: {scenario['goal']}", ""])
        lines.append("| # | Реплика | Восстановленный вопрос | Original hit | Resolved hit |")
        lines.append("|---|---|---|---:|---:|")
        for message in scenario["messages"]:
            if not message.get("expectedSource"):
                continue
            lines.append(
                f"| {message['number']} | {message['text']} | {message['resolved']} | "
                f"{'hit' if message.get('originalHit') else 'miss'} | "
                f"{'hit' if message.get('resolvedHit') else 'miss'} |"
            )
        lines.extend(
            [
                "",
                f"**Память к концу:** {json.dumps(scenario['memory'], ensure_ascii=False)}",
                "",
            ]
        )
    (REPORTS / "day25_scenarios.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()