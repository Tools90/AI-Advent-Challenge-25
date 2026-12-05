# Day 25: RAG-чат с памятью

## Итоги

- Сценариев: **2**
- Сообщений: **20**
- Неполных вопросов: **10**
- Hit по исходной фразе: **7/10**
- Hit после восстановления: **9/10**
- Ответов с источниками: **9/10**
- Цель сохранена: **2/2**

## Сценарии

### Сценарий 1. Цель: Понять, как в Day 23 устроен reranker

| # | Реплика | Восстановленный вопрос | Original hit | Resolved hit |
|---|---|---|---:|---:|
| 2 | А какой у него порог? | Какой threshold у cross-encoder `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` в Day 23 в режимах `vector_rerank` и `rewrite_hybrid_rerank` при `top-N=20` и `top-K=5`? | miss | hit |
| 4 | А сколько кандидатов до фильтра? | Сколько кандидатов (top-N) берётся до применения threshold в режимах `vector_rerank` и `rewrite_hybrid_rerank` в Day 23? | miss | hit |
| 6 | А как это связано с hybrid? | Как в Day 23 reranker связан с hybrid-поиском в режиме `rewrite_hybrid_rerank` (top-N=20, threshold=-2.0, top-K=5)? | hit | hit |
| 8 | А какой top-K остаётся после фильтра? | Какой top-K остаётся после фильтра threshold в режимах `vector_rerank` и `rewrite_hybrid_rerank` в Day 23 при `top-N=20` и threshold `-2.0`? | hit | hit |
| 9 | А какие top-N и top-K используются по умолчанию? | Какие значения top-N и top-K используются по умолчанию в Day 23 для режимов `vector_rerank` и `rewrite_hybrid_rerank` с cross-encoder `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` и threshold=-2.0? | hit | hit |

**Память к концу:** {"goal": "Понять, как в Day 23 устроен reranker", "constraints": [], "clarified": ["В Day 23 reranker — это cross-encoder `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`", "Reranker используется в режимах `vector_rerank` и `rewrite_hybrid_rerank`: сначала берутся top-N кандидатов (vector top-N или hybrid top-N), затем применяется threshold, после чего cross-encoder отбирает top-K", "Параметры сравнения: top-N=20, top-K=5, threshold=-2.0", "Порог (threshold) reranker равен -2.0", "В Day 23 упоминаются режимы поиска `vector_rerank` и `rewrite_hybrid_rerank` (в контексте использования reranker)", "Помимо `vector_rerank` и `rewrite_hybrid_rerank`, в Day 23 есть режимы `vector` (только эмбеддинги, top-K) и `hybrid` (vector + BM25)", "До фильтра (threshold) берётся top-N=20 кандидатов", "Связь с hybrid: в режиме `rewrite_hybrid_rerank` reranker применяется к top-N кандидатам, полученным из hybrid-поиска (vector + BM25), после чего threshold и cross-encoder отбирают top-K"], "open_questions": ["Что такое 'Day 23' — учебный курс, проект или документ?", "Как reranker взаимодействует с этапом поиска (retrieval)?", "Какие входные/выходные данные и метрики у reranker?", "Берутся ли цитаты из отобранных reranker'ом чанков (top-K)?", "Чем отличается `hybrid` от `rewrite_hybrid_rerank` помимо наличия reranker (например, этап rewrite запроса)?"]}

### Сценарий 2. Цель: Понять, какие индексы и порты используются в Day 21–22

| # | Реплика | Восстановленный вопрос | Original hit | Resolved hit |
|---|---|---|---:|---:|
| 2 | А файл index_structural.sqlite у structural? | Относится ли файл index_structural.sqlite к structural в Day 21, и какие ещё индексы и файлы structural и fixed есть в Day 21? | hit | hit |
| 4 | А файл index_fixed.sqlite у fixed? | Относится ли файл index_fixed.sqlite к fixed-индексу в Day 21, учитывая, что в каталоге data/ указаны индексы index_fixed.sqlite и index_structural.sqlite, а также manifest.json? | hit | hit |
| 6 | А на каком порту открывается Day 22? | На каком порту открывается веб-интерфейс Day 22? | miss | miss |
| 8 | Где лежит manifest.json? | Где в Day 21 лежит manifest.json относительно индексов index_fixed.sqlite и index_structural.sqlite в каталоге data/? | hit | hit |
| 10 | Сколько чанков в fixed? | Сколько чанков в fixed-индексе Day 21 (index_fixed.sqlite)? | hit | hit |

**Память к концу:** {"goal": "Найти индексы и файлы structural и fixed в Day 21", "constraints": [], "clarified": ["Пользователь интересуется содержимым Day 21", "Пользователь спрашивает, относится ли файл index_structural.sqlite к structural", "В найденных фрагментах недостаточно данных для ответа на предыдущий вопрос", "Файл index_structural.sqlite относится к structural-индексу в Day 21", "В Day 21 в каталоге data/ указаны индексы index_fixed.sqlite и index_structural.sqlite, а также manifest.json", "manifest.json находится в том же каталоге data/, что и индексы index_fixed.sqlite и index_structural.sqlite", "Пользователь спрашивает, относится ли файл index_fixed.sqlite к fixed", "Файл index_fixed.sqlite относится к fixed-индексу в Day 21", "Пользователь спрашивает, на каком порту открывается веб-интерфейс Day 22", "Повторный вопрос пользователя о порте Day 22: в найденных фрагментах нет данных для ответа", "Пользователь спрашивает, сколько чанков в structural-индексе Day 21", "В structural-индексе Day 21 — 268 чанков", "Повторный вопрос пользователя о расположении manifest.json: он находится в каталоге data/ вместе с индексами index_fixed.sqlite и index_structural.sqlite", "Пользователь спрашивает, чем fixed отличается от structural"], "open_questions": ["Что такое Day 21 (контекст: проект, курс, датасет)?", "Что означают structural и fixed в данном контексте?", "Где искать эти индексы и файлы?", "На каком порту открывается веб-интерфейс Day 22?", "Чем fixed-индекс отличается от structural-индекса в Day 21?"]}
