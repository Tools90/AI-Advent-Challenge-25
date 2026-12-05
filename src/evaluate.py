from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from .config import ROOT
from .embeddings import load_model
from .llm import DeepSeekClient, LLMError
from .rag import ask, retrieve

QUESTIONS_PATH = ROOT / "eval" / "questions.json"
INDEX_PATH = ROOT / "data" / "index_structural.sqlite"
REPORTS_DIR = ROOT / "reports"
TOP_K = 5
STRATEGY = "structural"


def rubric_correct(answer: str, facts: list[str]) -> bool:
    normalized = answer.lower()
    return all(fact.lower() in normalized for fact in facts)


def judge_answer(
    client: DeepSeekClient,
    question: str,
    expected_answer: str,
    answer: str,
) -> tuple[bool | None, str]:
    prompt = (
        "Ты — строгий экзаменатор. Сравни ответ студента с эталоном. "
        "Верни ТОЛЬКО JSON без пояснений: "
        '{"correct": true|false, "reason": "кратко"}.\n\n'
        f"Вопрос: {question}\n\n"
        f"Эталон: {expected_answer}\n\n"
        f"Ответ студента: {answer}"
    )
    try:
        result = client.chat(
            [
                {"role": "system", "content": "Ты проверяешь ответы строго и кратко, только JSON."},
                {"role": "user", "content": prompt},
            ],
            max_tokens=180,
        )
        text = result.content.strip()
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            return None, "judge: no JSON"
        data = json.loads(match.group(0))
        return bool(data.get("correct")), str(data.get("reason", ""))
    except (LLMError, json.JSONDecodeError, ValueError) as exc:
        return None, f"judge error: {exc}"


def main() -> None:
    parser = argparse.ArgumentParser(description="RAG vs no-RAG evaluation")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    questions = json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))
    if args.limit:
        questions = questions[: args.limit]
    if not INDEX_PATH.exists():
        raise SystemExit(f"Индекс не найден: {INDEX_PATH}")

    model = load_model()
    client = DeepSeekClient()
    if not client.configured:
        raise SystemExit("Нет API-ключа DeepSeek")

    rows = []
    for number, item in enumerate(questions, start=1):
        question = item["question"]
        print(f"[{number}/{len(questions)}] {question[:90]}")
        expected_source = item["expected_source"]
        facts = item["expected_facts"]
        expected_answer = item["expected_answer"]

        retrieved = retrieve(INDEX_PATH, model, question, top_k=TOP_K)
        retrieval_hit = all(
            any(
                result.source == expected_source and fact.lower() in result.content.lower()
                for result in retrieved
            )
            for fact in facts
        )

        rag = ask(
            question,
            use_rag=True,
            strategy=STRATEGY,
            top_k=TOP_K,
            model=model,
            client=client,
            index_path=INDEX_PATH,
        )
        plain = ask(
            question,
            use_rag=False,
            strategy=STRATEGY,
            top_k=TOP_K,
            model=model,
            client=client,
            index_path=INDEX_PATH,
        )

        rag_rubric = rubric_correct(str(rag["answer"]), facts)
        plain_rubric = rubric_correct(str(plain["answer"]), facts)
        rag_judge, rag_reason = judge_answer(client, question, expected_answer, str(rag["answer"]))
        plain_judge, plain_reason = judge_answer(client, question, expected_answer, str(plain["answer"]))
        rag_correct = rag_judge if rag_judge is not None else rag_rubric
        plain_correct = plain_judge if plain_judge is not None else plain_rubric
        if not retrieval_hit:
            error_type = "retrieval_miss"
        elif not rag_correct:
            error_type = "generation_miss"
        else:
            error_type = "correct"

        rows.append(
            {
                **item,
                "retrieval": {
                    "hit": retrieval_hit,
                    "top": [
                        {
                            "source": result.source,
                            "section": result.section,
                            "chunk_id": result.chunk_id,
                            "score": result.score,
                        }
                        for result in retrieved
                    ],
                },
                "rag": {
                    "answer": rag["answer"],
                    "correct": rag_correct,
                    "rubric": rag_rubric,
                    "judge": rag_judge,
                    "judgeReason": rag_reason,
                    "retrieved": rag.get("retrieved", []),
                    "request": rag["request"],
                    "response": rag["response"],
                    "usage": rag["usage"],
                    "latencyMs": rag["latencyMs"],
                },
                "noRag": {
                    "answer": plain["answer"],
                    "correct": plain_correct,
                    "rubric": plain_rubric,
                    "judge": plain_judge,
                    "judgeReason": plain_reason,
                    "request": plain["request"],
                    "response": plain["response"],
                    "usage": plain["usage"],
                    "latencyMs": plain["latencyMs"],
                },
                "errorType": error_type,
            }
        )

    rag_correct_count = sum(1 for row in rows if row["rag"]["correct"])
    plain_correct_count = sum(1 for row in rows if row["noRag"]["correct"])
    retrieval_hits = sum(1 for row in rows if row["retrieval"]["hit"])
    retrieval_misses = len(rows) - retrieval_hits
    generation_misses = sum(1 for row in rows if row["errorType"] == "generation_miss")
    summary = {
        "questions": len(rows),
        "topK": TOP_K,
        "strategy": STRATEGY,
        "ragCorrect": rag_correct_count,
        "noRagCorrect": plain_correct_count,
        "retrievalHits": retrieval_hits,
        "retrievalMisses": retrieval_misses,
        "generationMisses": generation_misses,
        "correct": sum(1 for row in rows if row["errorType"] == "correct"),
    }

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (REPORTS_DIR / "evaluation.json").write_text(
        json.dumps(
            {"summary": summary, "topK": TOP_K, "strategy": STRATEGY, "questions": rows},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    write_markdown(summary, rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"Отчёт: {REPORTS_DIR / 'evaluation.md'}")


def write_markdown(summary: dict[str, int], rows: list[dict[str, object]]) -> None:
    lines = [
        "# RAG vs no-RAG: контрольная проверка",
        "",
        "## Итоги",
        "",
        f"- Вопросов: **{summary['questions']}**",
        f"- Поиск: **top-{summary.get('topK', TOP_K)}** по индексу `{summary.get('strategy', STRATEGY)}`",
        f"- RAG верных: **{summary['ragCorrect']}**",
        f"- Без RAG верных: **{summary['noRagCorrect']}**",
        f"- Нужный чанк найден: **{summary['retrievalHits']}/{summary['questions']}**",
        f"- Retrieval miss: **{summary['retrievalMisses']}**",
        f"- Generation miss: **{summary['generationMisses']}**",
        "",
        "## По вопросам",
        "",
        "| # | Вопрос | Источник | Retrieval | RAG | No-RAG | Ошибка |",
        "|---|---|---|---:|---:|---:|---|",
    ]
    for index, row in enumerate(rows, start=1):
        lines.append(
            f"| {index} | {row['question']} | `{row['expected_source']}` | "
            f"{'hit' if row['retrieval']['hit'] else 'miss'} | "
            f"{'yes' if row['rag']['correct'] else 'no'} | "
            f"{'yes' if row['noRag']['correct'] else 'no'} | "
            f"{row['errorType']} |"
        )

    lines.extend(["", "## Ответы по вопросам", ""])
    for index, row in enumerate(rows, start=1):
        lines.extend(
            [
                f"### {index}. {row['question']}",
                "",
                f"**С RAG:** {str(row['rag']['answer'])[:1400]}",
                "",
                f"**Без RAG:** {str(row['noRag']['answer'])[:1400]}",
                "",
            ]
        )

    lines.extend(["", "## Разбор ошибок", ""])
    error_rows = [row for row in rows if row["errorType"] != "correct"]
    if not error_rows:
        lines.append("Ошибок не найдено: все вопросы получили верный ответ с RAG.")
        lines.append("")
    for index, row in enumerate(rows, start=1):
        if row["errorType"] == "correct":
            continue
        lines.extend(
            [
                f"### {index}. {row['question']}",
                "",
                f"- Ожидаемый источник: `{row['expected_source']}`",
                f"- Тип: **{row['errorType']}**",
                f"- Эталон: {row['expected_answer']}",
                f"- RAG: {row['rag']['answer']}",
                f"- Без RAG: {row['noRag']['answer']}",
                "",
            ]
        )
    (REPORTS_DIR / "evaluation.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
