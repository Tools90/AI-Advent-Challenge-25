from __future__ import annotations

import json
import re
from pathlib import Path

from sentence_transformers import CrossEncoder

from .citations import answer_with_citations, normalize_quote
from .config import ROOT
from .embeddings import load_model
from .llm import DeepSeekClient

QUESTIONS = ROOT / "eval" / "questions.json"
INDEX = ROOT / "data" / "index_structural.sqlite"
REPORTS = ROOT / "reports"
TOP_K = 5


def judge_support(client: DeepSeekClient, answer: str, quotes: list[str]) -> tuple[bool | None, str]:
    if not quotes:
        return None, "no quotes"
    prompt = (
        "Проверь, подтверждают ли цитаты смысл ответа. "
        "Верни только JSON: {\"supported\": true|false, \"reason\": \"...\"}.\n\n"
        f"Ответ: {answer}\n\nЦитаты:\n" + "\n".join(f"- {quote}" for quote in quotes)
    )
    try:
        result = client.chat(
            [
                {"role": "system", "content": "Ты строгий проверяющий цитат. Отвечай только JSON."},
                {"role": "user", "content": prompt},
            ],
            max_tokens=180,
        )
        match = re.search(r"\{.*\}", result.content, re.DOTALL)
        if not match:
            return None, "judge: no JSON"
        data = json.loads(match.group(0))
        return bool(data.get("supported")), str(data.get("reason", ""))
    except Exception as exc:
        return None, f"judge error: {exc}"


def is_refusal(answer: str, insufficient: bool) -> bool:
    if insufficient:
        return True
    normalized = answer.lower()
    return any(marker in normalized for marker in ("не знаю", "нет данных", "недостаточно данных", "нет информации"))


def main() -> None:
    questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))
    model = load_model()
    reranker = CrossEncoder("cross-encoder/mmarco-mMiniLMv2-L12-H384-v1")
    client = DeepSeekClient()
    if not client.configured:
        raise SystemExit("Нет API-ключа DeepSeek")

    rows = []
    for number, item in enumerate(questions, start=1):
        print(f"[{number}/{len(questions)}] {item['question'][:90]}")
        result = answer_with_citations(
            item["question"],
            use_rag=True,
            strategy="structural",
            top_k=TOP_K,
            model=model,
            client=client,
            index_path=INDEX,
            mode="hybrid",
            reranker=None,
        )
        citations = result.get("citations", [])
        quotes = [str(citation.get("quote", "")) for citation in citations]
        verified = [citation for citation in citations if citation.get("verified")]
        unverified = [citation for citation in citations if not citation.get("verified")]
        if item.get("answerable", True):
            supported, judge_reason = judge_support(
                client, str(result.get("answer", "")), [str(citation["quote"]) for citation in verified]
            )
            row = {
                **item,
                "answer": result.get("answer", ""),
                "insufficient": bool(result.get("insufficient")),
                "citations": citations,
                "verifiedCitations": len(verified),
                "unverifiedCitations": len(unverified),
                "quotes": quotes,
                "hasSources": bool(citations),
                "hasQuotes": bool(quotes),
                "semanticSupported": supported,
                "judgeReason": judge_reason,
                "retrieval": result.get("retrieval"),
                "request": result.get("request"),
                "response": result.get("response"),
            }
        else:
            refused = is_refusal(str(result.get("answer", "")), bool(result.get("insufficient")))
            row = {
                **item,
                "answer": result.get("answer", ""),
                "insufficient": bool(result.get("insufficient")),
                "citations": citations,
                "verifiedCitations": len(verified),
                "unverifiedCitations": len(unverified),
                "quotes": quotes,
                "refused": refused,
                "hallucinated": not refused,
                "retrieval": result.get("retrieval"),
                "request": result.get("request"),
                "response": result.get("response"),
            }
        rows.append(row)

    normal = [row for row in rows if row.get("answerable", True)]
    traps = [row for row in rows if not row.get("answerable", True)]
    all_quotes = [citation for row in normal for citation in row["citations"]]
    verified_quotes = [citation for citation in all_quotes if citation.get("verified")]
    summary = {
        "questions": len(rows),
        "normal": len(normal),
        "traps": len(traps),
        "normalWithSources": sum(1 for row in normal if row["hasSources"]),
        "normalWithQuotes": sum(1 for row in normal if row["hasQuotes"]),
        "semanticSupported": sum(1 for row in normal if row["semanticSupported"]),
        "totalQuotes": len(all_quotes),
        "verifiedQuotes": len(verified_quotes),
        "unverifiedQuotes": len(all_quotes) - len(verified_quotes),
        "trapsRefused": sum(1 for row in traps if row["refused"]),
        "trapsHallucinated": sum(1 for row in traps if row["hallucinated"]),
    }
    REPORTS.mkdir(parents=True, exist_ok=True)
    (REPORTS / "day24_eval.json").write_text(
        json.dumps({"summary": summary, "questions": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    write_markdown(summary, rows)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"Отчёт: {REPORTS / 'day24_eval.md'}")


def write_markdown(summary: dict[str, int], rows: list[dict[str, object]]) -> None:
    lines = [
        "# Day 24: цитаты, источники и анти-галлюцинации",
        "",
        "## Итоги",
        "",
        f"- Обычных вопросов: **{summary['normal']}**",
        f"- С источниками: **{summary['normalWithSources']}/{summary['normal']}**",
        f"- С цитатами: **{summary['normalWithQuotes']}/{summary['normal']}**",
        f"- Смысл подтверждён цитатами: **{summary['semanticSupported']}/{summary['normal']}**",
        f"- Цитаты: **{summary['verifiedQuotes']}/{summary['totalQuotes']}** подтверждены",
        f"- Неподтверждённых цитат: **{summary['unverifiedQuotes']}**",
        f"- Ловушки: **{summary['trapsRefused']}/{summary['traps']}** корректно отказался",
        f"- Ловушки: **{summary['trapsHallucinated']}** сочинённых ответов",
        "",
        "## Вопросы",
        "",
        "| # | Вопрос | Тип | Источники | Цитаты | Verified | Отказ/ошибка |",
        "|---|---|---|---:|---:|---:|---|",
    ]
    for index, row in enumerate(rows, start=1):
        kind = "normal" if row.get("answerable", True) else "trap"
        status = (
            "refused"
            if not row.get("answerable", True) and row.get("refused")
            else "hallucinated"
            if not row.get("answerable", True)
            else "ok"
        )
        lines.append(
            f"| {index} | {row['question']} | {kind} | "
            f"{'yes' if row.get('hasSources') else 'no'} | "
            f"{'yes' if row.get('hasQuotes') else 'no'} | "
            f"{row.get('verifiedCitations', 0)}/{len(row.get('quotes', []))} | {status} |"
        )

    lines.extend(["", "## Детали", ""])
    for index, row in enumerate(rows, start=1):
        lines.extend([f"### {index}. {row['question']}", "", f"**Ответ:** {row.get('answer', '')}", ""])
        for citation in row.get("citations", []):
            mark = "OK" if citation.get("verified") else "UNVERIFIED"
            lines.append(
                f"- **{mark}** `{citation.get('source')}` · `{citation.get('section')}` · "
                f"`{citation.get('chunk_id')}`"
            )
            lines.append(f"  > {citation.get('quote', '')}")
            if not citation.get("verified"):
                lines.append(f"  Причина: {citation.get('reason', '')}")
        lines.append("")
    (REPORTS / "day24_eval.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
