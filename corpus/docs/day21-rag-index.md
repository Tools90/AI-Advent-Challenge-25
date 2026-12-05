# AI Advent Challenge — День 21

Локальный индекс документов с эмбеддингами, метаданными и двумя стратегиями chunking.

## Что лежит в корпусе

- README проектов Day 6, 8, 16–20;
- исходный код Day 20 (Go);
- PDF-статья про Retrieval-Augmented Generation (`corpus/pdf/rag-russian.pdf`).

Итого: **19 документов, ~138 тыс. символов, ~77 страниц эквивалента, 19 PDF-страниц**.

## Пайплайн

```text
corpus/                 исходные документы
  docs/                 Markdown
  code/                 исходный код
  pdf/                  PDF

src/
  ingest.py             чтение MD, кода и PDF
  chunking.py           fixed-size и structural
  embeddings.py         multilingual MiniLM, 384d
  index_store.py        SQLite + эмбеддинги
  analysis.py           метрики и отчёт
  query.py              поиск по индексу
  pipeline.py           сборка всего
  app.py                локальный веб-интерфейс

web/
  index.html            кнопка сборки, статусы, отчёты

data/
  index_fixed.sqlite
  index_structural.sqlite
  manifest.json

reports/
  comparison.md
  comparison.json
  query_demo.md
```

## Запуск

Веб-интерфейс с кнопкой сборки:

```powershell
.\.venv\Scripts\python.exe -m src.app
```

Открыть: `http://127.0.0.1:8091`

Кнопка **«Построить индексы»** запускает пайплайн, показывает лог и обновляет карточки индексов/сравнения. Отчёты открываются в нижней панели.

Кнопка **«Очистить индексы и отчёты»** удаляет SQLite-индексы, manifest и отчёты, возвращая приложение в состояние первого запуска. Корпус документов и виртуальное окружение не затрагиваются.

Вкладка **«Чанки»** показывает содержимое обоих индексов: стратегию, источник, раздел, размер, токены, текст чанка и найденные проблемы нарезки. Есть фильтры по источнику, типу, тексту и режим «только проблемные».

CLI-вариант:

```powershell
.\.venv\Scripts\python.exe -m src.pipeline
```

Первый запуск скачает модель `paraphrase-multilingual-MiniLM-L12-v2` (~120 МБ) в кэш Hugging Face.

## Поиск

```powershell
.\.venv\Scripts\python.exe -m src.query "Как оркестратор маршрутизирует MCP-вызовы?"
.\.venv\Scripts\python.exe -m src.query --index fixed "Как считается бюджет поездки?"
```

## Стратегии

**fixed** — окно 600 символов, перекрытие 80. Границы не учитывают структуру.

**structural** — Markdown по заголовкам, код по функциям/типам, PDF по страницам. Длинные секции делятся с сохранением заголовка или сигнатуры.

Метаданные каждого чанка: `chunk_id`, `strategy`, `source`, `title`, `section`, `content_type`, `chunk_index`, `char_start`, `char_end`, `char_count`, `token_count`.

## Метрики сравнения

- количество чанков и распределение размеров;
- разрывы предложений;
- разрывы функций в коде;
- разрывы таблиц и списков;
- чанки без контекста: без заголовка/страницы, без сигнатуры, таблица без шапки, список без вступления;
- 3 примера проблемных чанков для каждой стратегии.

Результат сохраняется в `reports/comparison.md` и `reports/comparison.json`.

## Проверка

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Пример результата

```text
fixed:      чанков=271, разрывы any=270, без контекста=145
structural: чанков=268, разрывы any=78,  без контекста=10
```

Structural заметно лучше сохраняет контекст, но создаёт больше мелких чанков вокруг кода и заголовков.
