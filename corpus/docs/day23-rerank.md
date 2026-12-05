# AI Advent Challenge — День 23

Реранкинг и фильтрация: векторный поиск, BM25, threshold, cross-encoder reranker и query rewrite.

## Запуск

```powershell
cd "C:\Job\std\AI Advent challenge\AI-Advent-Challenge-23"
.\.venv\Scripts\python.exe -m src.app
```

Открыть: `http://127.0.0.1:8093`

Ключ DeepSeek читается из `api_key.txt` или `DEEPSEEK_API_KEY`. `api_key.txt` и `.env` исключены из Git.

## Поисковые режимы

| Режим | Что делает |
|---|---|
| `vector` | только эмбеддинги, top-K |
| `vector_rerank` | vector top-N → threshold → cross-encoder → top-K |
| `hybrid` | vector + BM25 |
| `rewrite_hybrid_rerank` | LLM переписывает запрос → hybrid top-N → threshold → cross-encoder → top-K |

Reranker: `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`.

Параметры сравнения: `top-N=20`, `top-K=5`, `threshold=-2.0`.

## Интерфейс

- **Поиск** — чат по базе с выбором режима, top-K и показом исходного/переписанного запроса, найденных и отброшенных чанков;
- **Сравнение** — запуск матрицы `4 режима × 2 индекса`, hit/miss/junk и детали каждого поиска;
- **Чанки** — просмотр содержимого structural-индекса.

## Сравнение

```powershell
.\.venv\Scripts\python.exe -m src.compare23
```

Результаты:

```text
reports/day23_comparison.md
reports/day23_comparison.json
```

Текущие результаты на top-5:

| Вариант | Индекс | Hit | Junk |
|---|---|---:|---:|
| vector | fixed | 7/10 | 40 |
| vector | structural | 4/10 | 43 |
| vector_rerank | fixed | 5/10 | 19 |
| vector_rerank | structural | 4/10 | 22 |
| hybrid | fixed | 6/10 | 41 |
| hybrid | structural | 7/10 | 41 |
| rewrite_hybrid_rerank | fixed | 6/10 | 24 |
| rewrite_hybrid_rerank | structural | 5/10 | 23 |

Реранкер снижает мусор в контексте (junk rate), но при жёстком пороге может терять полезные чанки. Hybrid дал лучший hit-rate: 7/10 на structural и 6/10 на fixed.

## Тесты

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```