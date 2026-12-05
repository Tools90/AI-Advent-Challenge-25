from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_dotenv(path: Path | None = None) -> None:
    env_path = path or ROOT / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def env(name: str, default: str = "") -> str:
    load_dotenv()
    return os.getenv(name, default).strip() or default


def api_key() -> str:
    load_dotenv()
    key = env("DEEPSEEK_API_KEY")
    if key:
        return key
    key_file = ROOT / env("DEEPSEEK_API_KEY_FILE", "api_key.txt")
    if not key_file.exists():
        return ""
    value = key_file.read_text(encoding="utf-8-sig").strip()
    if value == "sk-your-key-here":
        return ""
    return value


def deepseek_config() -> dict[str, str]:
    return {
        "base_url": env("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/"),
        "model": env("DEEPSEEK_MODEL", "deepseek-flash"),
        "api_key": api_key(),
    }
