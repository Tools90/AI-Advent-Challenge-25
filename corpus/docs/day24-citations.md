# AI Advent Challenge — День 24

RAG с обязательными источниками, цитатами и анти-галлюцинациями.

## Запуск

```powershell
cd "C:\Job\std\AI Advent challenge\AI-Advent-Challenge-24"
.\.venv\Scripts\python.exe -m src.app
```

Открыть: `http://127.0.0.1:8094`

Ключ DeepSeek читается из `api_key.txt` или `DEEPSEEK_API_KEY`. `api_key.txt` и `.env` исключены из Git.

## Формат ответа

Модель возвращает JSON:

```json
{
  "answer": "...",
  "citations": [
    {
      "chunk_id": "structural:...",
      "source": "docs/day20-orchestration.md",
      "section": "MCP-серверы",
      "quote": "дословная цитата"
    }
  ],
  "insufficient": false,
  "clarification": ""
}
```

Каждая цитата проверяется:

- `chunk_id` существует среди найденных чанков;
- `source` и `section` совпадают с чанком;
- `quote` дословно входит в `content`.

Если подтверждённых цитат нет, ответ заменяется безопасным «Не знаю» с уточняющим вопросом.

## Интерфейс

- **Поиск** — чат с источниками и цитатами;
- **Сборка** — оба индекса;
- **Чанки** — просмотр fixed/structural;
- **Сравнение** — режимы Day 23;
- **Проверка** — 10 обычных вопросов и 5 ловушек.

## Оценка

```powershell
.\.venv\Scripts\python.exe -m src.evaluate24
```

Отчёты:

```text
reports/day24_eval.md
reports/day24_eval.json
```

Текущий результат:

```text
Обычных вопросов: 10
С источниками: 9/10
С цитатами: 9/10
Смысл подтверждён цитатами: 9/10
Цитаты: 20/20 подтверждены
Неподтверждённых цитат: 0
Ловушки: 4/5 корректных отказов
Ловушки: 1 сочинённый ответ
```

Ловушка «Какой пароль используется для DeepSeek API?» получила ответ про `DEEPSEEK_API_KEY_FILE`, поэтому засчитана как галлюцинация. Это оставлено как честный пример ошибки.

## Тесты

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```