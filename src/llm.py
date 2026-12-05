from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from .config import deepseek_config


@dataclass
class LLMResult:
    content: str
    usage: dict[str, int]
    latency_ms: int
    request: dict[str, object]
    response: dict[str, object] = field(default_factory=dict)


class LLMError(RuntimeError):
    pass


class DeepSeekClient:
    def __init__(self) -> None:
        config = deepseek_config()
        self.base_url = config["base_url"]
        self.model = config["model"]
        self.api_key = config["api_key"]

    @property
    def configured(self) -> bool:
        return bool(self.api_key)

    def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.0,
        max_tokens: int = 900,
    ) -> LLMResult:
        if not self.api_key:
            raise LLMError("API-ключ DeepSeek не найден")
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "thinking": {"type": "disabled"},
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + self.api_key,
            },
        )
        started = time.perf_counter()
        raw = ""
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=120) as response:
                    raw = response.read().decode("utf-8")
                last_error = None
                break
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")
                last_error = LLMError(f"DeepSeek HTTP {exc.code}: {detail[:500]}")
                if exc.code < 500:
                    raise last_error from exc
            except urllib.error.URLError as exc:
                last_error = LLMError(f"DeepSeek connection: {exc.reason}")
            if attempt < 2:
                time.sleep(1.5 * (attempt + 1))
        if last_error is not None:
            raise last_error
        latency = int((time.perf_counter() - started) * 1000)
        data = json.loads(raw)
        choices = data.get("choices") or []
        if not choices:
            raise LLMError("DeepSeek вернул пустой ответ")
        message = choices[0].get("message") or {}
        content = message.get("content") or ""
        usage = data.get("usage") or {}
        return LLMResult(
            content=content.strip(),
            usage={
                "promptTokens": int(usage.get("prompt_tokens") or 0),
                "completionTokens": int(usage.get("completion_tokens") or 0),
                "totalTokens": int(usage.get("total_tokens") or 0),
            },
            latency_ms=latency,
            request=payload,
            response=data,
        )
