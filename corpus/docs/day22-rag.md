# AI Advent Challenge — День 22

Первый RAG-запрос: вопрос → поиск релевантных чанков → контекст → LLM.

## Что внутри

- локальный индекс и эмбеддинги из Day 21;
- чат с переключателем **RAG / без RAG**;
- над ответом модели раскрывается запрос к LLM и её ответ;
- найденные чанки показываются под ответом;
- 10 контрольных вопросов;
- автоматическая оценка RAG и no-RAG;
- разбор ошибок: `retrieval_miss` и `generation_miss`.

## Запуск

```powershell
cd "C:\Job\std\AI Advent challenge\AI-Advent-Challenge-22"
.\.venv\Scripts\python.exe -m src.app
```

Открыть: `http://127.0.0.1:8092`

Для чата нужен ключ DeepSeek в `api_key.txt` или `DEEPSEEK_API_KEY` в `.env`.

## Как работает RAG

```text
вопрос
  ↓
эмбеддинг + лексический BM25-поиск
  ↓
top-15 чанков из SQLite
  ↓
system prompt с source / section / chunk_id
  ↓
DeepSeek
  ↓
ответ + использованные чанки
```

Без RAG тот же вопрос идёт в DeepSeek без контекста.

## UI

- вкладка **«Поиск»** — вопросы и ответы, RAG on/off, выбор индекса, top-K;
- вкладка **«Сборка»** — пересобрать индексы;
- вкладка **«Чанки»** — просмотр содержимого индексов;
- вкладка **«Отчёты»** — сравнение стратегий, query demo и evaluation.

## Контрольные вопросы

`eval/questions.json` содержит 10 вопросов. Для каждого зафиксированы:

- `question`;
- `expected_source`;
- `expected_facts`;
- `expected_answer`.

Запуск оценки:

```powershell
.\.venv\Scripts\python.exe -m src.evaluate
```

Результат:

```text
reports/evaluation.md
reports/evaluation.json
```

Текущий прогон на **top-5**:

- RAG верных: **9/10**
- Без RAG верных: **5/10**
- Нужный чанк найден: **7/10**
- Retrieval miss: **3**
- Generation miss: **0**

Три retrieval miss показывают, что при строгом top-5 нужные чанки Day 21 не всегда попадают в выдачу. При этом RAG всё равно ответил верно на 9 вопросов. В качестве PDF используется русскоязычный обзор `corpus/pdf/rag-russian.pdf`.

## Метрики

- **retrieval hit** — в top-K найден чанк нужного источника с ожидаемым фактом;
- **retrieval miss** — нужный чанк не попал в выдачу;
- **generation miss** — контекст найден, но ответ неверный;
- **correct** — контекст найден и ответ верный.

Оценка гибридная: ключевые факты + LLM-судья по эталонному ответу.
