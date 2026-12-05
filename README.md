# AI Advent Challenge — День 25

Мини-чат с RAG, историей диалога и памятью задачи.

## Запуск

```powershell
cd "C:\Job\std\AI Advent challenge\AI-Advent-Challenge-25"
.\.venv\Scripts\python.exe -m src.app
```

Открыть: `http://127.0.0.1:8095`

Ключ DeepSeek читается из `api_key.txt` или `DEEPSEEK_API_KEY`. `api_key.txt` и `.env` исключены из Git.

## Как работает

```text
новая реплика
  ↓
structured memory update
  ↓
восстановление standalone-вопроса из истории и памяти
  ↓
RAG-поиск top-5
  ↓
ответ с источниками и цитатами
  ↓
сохранение turn и памяти
```

История и память хранятся в `data/chat25.json`.

## Память задачи

Для каждого диалога сохраняются:

- `goal` — цель;
- `constraints` — ограничения;
- `clarified` — уже уточнённые факты;
- `open_questions` — что осталось уточнить.

Память обновляется отдельным structured LLM-вызовом после каждой реплики и показывается в сайдбаре.

## Ответы

Используются источники и цитаты Day 24:

- `source`;
- `section`;
- `chunk_id`;
- дословная `quote`;
- проверка цитат;
- fallback «Не знаю» при слабом контексте.

## Сценарии

```powershell
.\.venv\Scripts\python.exe -m src.evaluate25
```

Два сценария по 10 сообщений, в каждом 5 неполных вопросов.

Отчёты:

```text
reports/day25_scenarios.md
reports/day25_scenarios.json
```

Текущий результат:

```text
Сценариев: 2
Сообщений: 20
Неполных вопросов: 10
Hit по исходной фразе: 3/10
Hit после восстановления: 5/10
Ответов с источниками: 6/10
Цель сохранена: 2/2
```

## Интерфейс

- **Поиск** — чат с памятью, восстановлением вопроса, источниками и цитатами;
- **Сборка** — fixed/structural индексы;
- **Чанки** — просмотр индексов;
- **Сценарии** — запуск двух диалогов и сравнение original/resolved.

## Тесты

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```