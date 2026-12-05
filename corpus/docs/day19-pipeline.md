# AI Advent Challenge — День 19

Композиция MCP-инструментов: погодный пайплайн.

## Пайплайн

```text
search_weather(city)
        ↓
create_weather_report(observation)
        ↓
save_report_to_file(filename, content)
```

Правила:

- `search_weather` вернул `found: false` → цепочка останавливается;
- `create_weather_report` вернул ошибку → сохранение не выполняется;
- `save_report_to_file` вызывается только при успешном отчёте.

## MCP-инструменты

```text
search_weather
create_weather_report
save_report_to_file
```

## Тестовые переключатели

В UI:

- **«Отдавать пустой ответ в search_weather»**;
- **«Отдавать ошибку в create_weather_report»**.

Флаги сохраняются в `data/weather/flags.json` и читаются MCP-сервером.

## Запуск

```powershell
go run .
```

Порт: `8089`.

## Проверка

### Успешный сценарий

Город: `Москва`.

Ожидаемо:

```text
search_weather: ok
create_weather_report: ok
save_report_to_file: ok
```

Файл сохраняется в `data/pipeline/`.

### Пустой ответ

Включить «Отдавать пустой ответ в search_weather».

Ожидаемо:

```text
search_weather: stopped
```

`create_weather_report` и `save_report_to_file` не вызываются.

### Ошибка отчёта

Включить «Отдавать ошибку в create_weather_report».

Ожидаемо:

```text
search_weather: ok
create_weather_report: error
```

Файл не сохраняется.

## Тесты

```powershell
go test ./...
go vet ./...
```
