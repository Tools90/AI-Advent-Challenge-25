# AI Advent Challenge — День 17

Свой MCP-сервер вокруг реального Open-Meteo API.

## Что реализовано

- Go-агент с tool calling из Дня 6;
- собственный MCP-сервер `weather` по stdio;
- инструмент `get_weather(city)`;
- реальные запросы к Open-Meteo:
  - geocoding;
  - current weather;
- MCP-инструмент подключён к агенту как `mcp__weather__get_weather`;
- локальные инструменты сохранены:
  - `calculate`
  - `convert_currency`
  - `get_current_time`.

## Архитектура

```text
LLM
  → mcp__weather__get_weather
    → Go MCP server (дочерний процесс)
      → Open-Meteo geocoding
      → Open-Meteo forecast
    ← WeatherResult
  ← ответ пользователю
```

Один бинарник:

```text
app                 — агент и UI
app mcp-server      — MCP-сервер
```

## Запуск

```powershell
go run .
```

Порт приложения: `8087`.

## Проверка

Запрос:

```text
Какая сейчас погода в Москве? Используй MCP-инструмент.
```

Ожидаемо:

- вызов `mcp__weather__get_weather`;
- аргумент `{"city":"Москва"}`;
- реальные температура, влажность, ветер и состояние погоды.

## Переменные окружения

```text
PORT=8087
DEEPSEEK_API_KEY_FILE=api_key.txt
DEEPSEEK_BASE_URL=https://api.deepseek.com
DEEPSEEK_MODEL=deepseek-flash
MCP_SERVER=weather
```

## Тесты

```powershell
go test ./...
go vet ./...
```
