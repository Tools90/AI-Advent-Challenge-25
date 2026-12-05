from __future__ import annotations

import json
import re
from pathlib import Path

from .llm import DeepSeekClient


def empty_memory() -> dict[str, object]:
    return {"goal": "", "constraints": [], "clarified": [], "open_questions": []}


SYSTEM = (
    "Ты обновляешь память задачи. Верни только JSON с полями "
    '{"goal": "...", "constraints": ["..."], "clarified": ["..."], "open_questions": ["..."]}. '
    "goal — исходная цель диалога; constraints — ограничения; clarified — уже установленные факты; "
    "open_questions — что ещё нужно уточнить. Сохраняй ранее известные факты, не теряй цель."
)


def _parse_json(text: str) -> dict[str, object] | None:
    text = re.sub(r"^```(?:json)?\s*", "", text.strip())
    text = re.sub(r"\s*```$", "", text)
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else None
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            return None
        try:
            value = json.loads(match.group(0))
            return value if isinstance(value, dict) else None
        except json.JSONDecodeError:
            return None


def update_memory(
    client: DeepSeekClient,
    memory: dict[str, object],
    user_message: str,
    history: list[dict[str, str]],
) -> tuple[dict[str, object], dict[str, object]]:
    context = "\n".join(
        f"{item['role']}: {item['content']}" for item in history[-12:]
    )
    prompt = (
        f"Текущая память:\n{json.dumps(memory, ensure_ascii=False)}\n\n"
        f"Последние реплики:\n{context or '(пусто)'}\n\n"
        f"Новая реплика пользователя:\n{user_message}\n\n"
        "Верни обновлённую память JSON:"
    )
    try:
        result = client.chat(
            [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
            max_tokens=500,
        )
        parsed = _parse_json(result.content)
        if parsed is None:
            return memory, {"ok": False, "error": "memory JSON parse failed", "raw": result.content}
        old_goal = str(memory.get("goal", "")).strip()
        new_goal = str(parsed.get("goal", "")).strip() or old_goal
        updated = {
            "goal": new_goal,
            "constraints": parsed.get("constraints", memory.get("constraints", [])),
            "clarified": parsed.get("clarified", memory.get("clarified", [])),
            "open_questions": parsed.get("open_questions", memory.get("open_questions", [])),
        }
        return updated, {
            "ok": True,
            "request": result.request,
            "response": result.response,
            "usage": result.usage,
        }
    except Exception as exc:
        return memory, {"ok": False, "error": str(exc)}


def resolve_question(
    client: DeepSeekClient,
    question: str,
    history: list[dict[str, str]],
    memory: dict[str, object],
) -> tuple[str, dict[str, object]]:
    if not history:
        return question, {"ok": True, "original": question, "resolved": question, "skipped": True}
    context = "\n".join(
        f"{item['role']}: {item['content']}" for item in history[-12:]
    )
    prompt = (
        "Восстанови полный самостоятельный вопрос для поиска по базе. "
        "Используй историю и память задачи. Сохрани технические термины, имена, порты и пути. "
        "Не отвечай на вопрос, верни только одну строку.\n\n"
        f"Память задачи:\n{json.dumps(memory, ensure_ascii=False)}\n\n"
        f"История:\n{context}\n\n"
        f"Текущая реплика: {question}"
    )
    try:
        result = client.chat(
            [
                {"role": "system", "content": "Ты восстанавливаешь контекст диалога. Отвечай только вопросом."},
                {"role": "user", "content": prompt},
            ],
            max_tokens=100,
        )
        resolved = result.content.strip().strip('"').strip("'")
        return resolved or question, {
            "ok": True,
            "original": question,
            "resolved": resolved or question,
            "request": result.request,
            "response": result.response,
        }
    except Exception as exc:
        return question, {"ok": False, "error": str(exc), "original": question, "resolved": question}


def load_conversation(path: Path) -> dict[str, object]:
    if not path.exists():
        return {"turns": [], "memory": empty_memory()}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"turns": [], "memory": empty_memory()}


def save_conversation(path: Path, state: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
