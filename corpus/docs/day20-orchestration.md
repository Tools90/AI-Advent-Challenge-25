# AI Advent Challenge — День 20

Оркестрация нескольких MCP-серверов: агент собирает инструменты в один список, маршрутизирует вызовы по владельцу и продолжает работу при отказе одного сервера.

## MCP-серверы

| Сервер | Тип | Инструменты |
|---|---|---|
| `weather` | свой | `search_weather`, `ping` |
| `finance` | свой | `calculate_trip_budget`, `convert_currency`, `ping` |
| `filesystem` | чужой, официальный | `read_file`, `write_file`, `list_directory`, ... |

Все инструменты отдаются модели с префиксом сервера:

```text
weather__search_weather
weather__ping
finance__calculate_trip_budget
finance__convert_currency
finance__ping
filesystem__write_file
```

Одинаковые `ping` на weather и finance не конфликтуют: реестр хранит маршрут `имя инструмента → сервер + исходное имя`, поэтому вызов уходит в нужное соединение.

## Сценарий

```text
Спланируй поездку в Москву на 3 дня с бюджетом 8000 рублей в день.
Узнай погоду, посчитай бюджет в рублях и долларах и сохрани отчёт
в файл moscow-trip.md в разрешённой папке.
```

Ожидаемая длинная цепочка:

```text
weather__search_weather
finance__calculate_trip_budget
finance__convert_currency
filesystem__write_file
```

Отчёт сохраняется в `data/reports/`.

## Эмуляция ошибки weather

В UI есть галочка **«Ошибка в weather MCP»**. Когда она включена, `weather__search_weather` и `weather__ping` возвращают ошибку недоступности, а finance и filesystem продолжают работать. Агент обязан сообщить об ошибке и не придумывать погоду.

Флаг хранится в `data/weather/flags.json` и меняется без перезапуска сервера:

```http
GET  /api/weather/flags
POST /api/weather/flags
{"errorWeather": true}
```

## Отказ сервера

Проверка запуска без filesystem:

```powershell
$env:MCP_FILESYSTEM_ENABLED = "false"
go run .
```

Погода и финансы продолжают работать. На попытке сохранить отчёт агент сообщает, что `filesystem` MCP недоступен, и не выдумывает путь или содержимое файла.

Также можно запустить все серверы, а затем завершить процесс filesystem: инструмент вернёт ошибку соединения, остальные серверы продолжат отвечать.

## Запуск

```powershell
go run .
```

Открыть: `http://localhost:8090`

Для чужого filesystem-сервера нужен Node.js/npx. По умолчанию команда ищется в стандартной папке Node.js; при необходимости задайте:

```text
MCP_FILESYSTEM_COMMAND=C:\Program Files\nodejs\npx.cmd
MCP_FILESYSTEM_ROOT=data/reports
MCP_FILESYSTEM_ENABLED=true
```

## Проверка

```powershell
go test ./...
go vet ./...
```

Тесты покрывают:

- namespacing и разрешение одинаковых имён;
- раздельное состояние серверов;
- ошибку вызова недоступного сервера;
- финансовые инструменты и дубли `ping`;
- тестовую ошибку weather при живых finance/filesystem;
- запрет выдумывать результат при недоступном filesystem.
