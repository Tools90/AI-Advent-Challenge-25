from __future__ import annotations

import argparse
import json
from pathlib import Path

from sentence_transformers import CrossEncoder

from .config import ROOT
from .embeddings import load_model
from .llm import DeepSeekClient
from .rag import search_mode, _serialize_chunks

QUESTIONS = ROOT / "eval" / "questions.json"
DATA_DIR = ROOT / "data"
REPORTS_DIR = ROOT / "reports"
MODES = ["vector", "vector_rerank", "hybrid", "rewrite_hybrid_rerank"]
STRATEGIES = ["fixed", "structural"]
TOP_N = 20
TOP_K = 5
THRESHOLD = -2.0


def relevant(chunk: dict[str, object], item: dict[str, object]) -> bool:
    return chunk["source"] == item["expected_source"] and any(
        str(fact).lower() in str(chunk["content"]).lower()
        for fact in item["expected_facts"]
    )


def run() -> None:
    questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    model = load_model()
    reranker = CrossEncoder("cross-encoder/mmarco-mMiniLMv2-L12-H384-v1")
    client = DeepSeekClient()
    if not client.configured:
        raise SystemExit("Нет API-ключа DeepSeek")

    rows = []
    for number, item in enumerate(questions, start=1):
        print(f"[{number}/{len(questions)}] {item['question'][:90]}")
        modes: dict[str, dict[str, object]] = {}
        for mode in MODES:
            for strategy in STRATEGIES:
                trace = search_mode(
                    DATA_DIR / f"index_{strategy}.sqlite",
                    model,
                    item["question"],
                    mode=mode,
                    top_k=TOP_K,
                    top_n=TOP_N,
                    threshold=THRESHOLD,
                    reranker=reranker if "rerank" in mode else None,
                    client=client if mode.startswith("rewrite") else None,
                )
                after = trace["after"]
                hit = all(
                    any(
                        chunk.source == item["expected_source"]
                        and str(fact).lower() in chunk.content.lower()
                        for chunk in after
                    )
                    for fact in item["expected_facts"]
                )
                junk = sum(1 for chunk in after if not relevant(
                    {
                        "source": chunk.source,
                        "content": chunk.content,
                    },
                    item,
                ))
                modes.setdefault(mode, {})[strategy] = {
                    "hit": hit,
                    "junk": junk,
                    "afterCount": len(after),
                    "topN": trace["topN"],
                    "searchQuery": trace["searchQuery"],
                    "rewrite": trace.get("rewrite"),
                    "before": _serialize_chunks(trace["before"]),
                    "after": _serialize_chunks(after),
                    "dropped": _serialize_chunks(trace["dropped"]),
                }
        rows.append({**item, "results": modes})

    summary = {}
    for mode in MODES:
        summary[mode] = {}
        for strategy in STRATEGIES:
            entries = [row["results"][mode][strategy] for row in rows]
            hits = sum(1 for entry in entries if entry["hit"])
            junk = sum(int(entry["junk"]) for entry in entries)
            after = sum(int(entry["afterCount"]) for entry in entries)
            summary[mode][strategy] = {
                "hits": hits,
                "misses": len(entries) - hits,
                "junk": junk,
                "junkRate": round(junk / max(1, after), 3),
                "avgAfter": round(after / max(1, len(entries)), 1),
            }

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    output = {
        "meta": {
            "topK": TOP_K,
            "topN": TOP_N,
            "threshold": THRESHOLD,
            "modes": MODES,
            "strategies": STRATEGIES,
        },
        "summary": summary,
        "questions": rows,
    }
    (REPORTS_DIR / "day23_comparison.json").write_text(
        json.dumps(output, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    write_markdown(output)


def write_markdown(output: dict[str, object]) -> None:
    summary = output["summary"]
    lines = [
        "# Day 23: сравнение поиска",
        "",
        f"top-N до фильтра: **{output['meta']['topN']}**, "
        f"top-K после: **{output['meta']['topK']}**, "
        f"порог reranker: **{output['meta']['threshold']}**.",
        "",
        "| Вариант | Индекс | Hit | Miss | Junk | Junk rate | Ср. контекст |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for mode in MODES:
        for strategy in STRATEGIES:
            data = summary[mode][strategy]
            lines.append(
                f"| {mode} | {strategy} | {data['hits']}/10 | {data['misses']} | "
                f"{data['junk']} | {data['junkRate']:.0%} | {data['avgAfter']} |"
            )

    lines.extend(
        [
            "",
            "## Что сравнивалось",
            "",
            "- **vector** — только векторный поиск, top-5.",
            "- **vector_rerank** — vector top-20 → threshold → cross-encoder → top-5.",
            "- **hybrid** — вектор + BM25, top-5.",
            "- **rewrite_hybrid_rerank** — LLM переписывает запрос → hybrid top-20 → "
            "threshold → cross-encoder → top-5.",
            "",
            "## Вопросы",
            "",
            "| # | Вопрос | Ожидаемый источник |",
            "|---|---|---|",
        ]
    )
    for index, row in enumerate(output["questions"], start=1):
        lines.append(f"| {index} | {row['question']} | `{row['expected_source']}` |")
    (REPORTS_DIR / "day23_comparison.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.parse_args()
    run()
