from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from markdown_it import MarkdownIt

from .config import deepseek_config, load_dotenv
from .embeddings import load_model
from .llm import DeepSeekClient, LLMError
from .citations import answer_with_citations
from .engine25 import answer_turn
from .memory25 import empty_memory, load_conversation, save_conversation
from sentence_transformers import CrossEncoder

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
DATA_DIR = ROOT / "data"
REPORTS_DIR = ROOT / "reports"
CONVERSATION_PATH = DATA_DIR / "chat25.json"
BUILD_REPORTS = {"comparison.md", "query_demo.md", "evaluation.md"}
RESET_FILES = [
    CONVERSATION_PATH,
    DATA_DIR / "index_fixed.sqlite",
    DATA_DIR / "index_structural.sqlite",
    DATA_DIR / "manifest.json",
    REPORTS_DIR / "comparison.json",
    REPORTS_DIR / "comparison.md",
    REPORTS_DIR / "query_demo.md",
    REPORTS_DIR / "evaluation.json",
    REPORTS_DIR / "evaluation.md",
    REPORTS_DIR / "day23_comparison.json",
    REPORTS_DIR / "day23_comparison.md",
    REPORTS_DIR / "day24_eval.json",
    REPORTS_DIR / "day24_eval.md",
    REPORTS_DIR / "day25_scenarios.json",
    REPORTS_DIR / "day25_scenarios.md",
]
MARKDOWN = MarkdownIt("commonmark", {"html": False}).enable("table")

_rag_lock = threading.Lock()
_rag_model = None
_rag_client: DeepSeekClient | None = None
_reranker = None

_eval_lock = threading.Lock()
_eval_state: dict[str, object] = {
    "running": False,
    "logs": "",
    "exitCode": None,
    "startedAt": None,
    "finishedAt": None,
    "error": "",
}

_compare_lock = threading.Lock()
_compare_state: dict[str, object] = {
    "running": False,
    "logs": "",
    "exitCode": None,
    "startedAt": None,
    "finishedAt": None,
    "error": "",
}

_cite_lock = threading.Lock()
_cite_state: dict[str, object] = {
    "running": False,
    "logs": "",
    "exitCode": None,
    "startedAt": None,
    "finishedAt": None,
    "error": "",
}

_scenario_lock = threading.Lock()
_scenario_state: dict[str, object] = {
    "running": False,
    "logs": "",
    "exitCode": None,
    "startedAt": None,
    "finishedAt": None,
    "error": "",
}

_build_lock = threading.Lock()
_build_state: dict[str, object] = {
    "running": False,
    "logs": "",
    "exitCode": None,
    "startedAt": None,
    "finishedAt": None,
    "error": "",
}


def read_json(path: Path) -> dict[str, object] | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def index_info(name: str) -> dict[str, object]:
    path = DATA_DIR / f"index_{name}.sqlite"
    if not path.exists():
        return {"exists": False, "chunks": 0, "bytes": 0}
    info: dict[str, object] = {"exists": True, "bytes": path.stat().st_size, "chunks": 0}
    try:
        connection = sqlite3.connect(path)
        try:
            info["chunks"] = connection.execute("SELECT count(*) FROM chunks").fetchone()[0]
            meta = dict(connection.execute("SELECT key, value FROM meta").fetchall())
            info["model"] = json.loads(meta.get("model", '""'))
            info["dimension"] = json.loads(meta.get("dimension", "0"))
        finally:
            connection.close()
    except (OSError, sqlite3.Error):
        pass
    return info


def current_state() -> dict[str, object]:
    manifest = read_json(DATA_DIR / "manifest.json") or {}
    conversation = load_conversation(CONVERSATION_PATH)
    comparison = read_json(REPORTS_DIR / "comparison.json") or {}
    evaluation = read_json(REPORTS_DIR / "evaluation.json") or {}
    config = deepseek_config()
    corpus_files = []
    corpus_dir = ROOT / "corpus"
    if corpus_dir.exists():
        corpus_files = [path for path in corpus_dir.rglob("*") if path.is_file()]
    indexes = {"fixed": index_info("fixed"), "structural": index_info("structural")}
    build = dict(_build_state)
    if build["running"] and build["startedAt"]:
        build["elapsedSeconds"] = round(
            time.time() - datetime.fromisoformat(str(build["startedAt"])).timestamp(), 1
        )
    return {
        "manifest": manifest,
        "turns": conversation.get("turns", []),
        "memory": conversation.get("memory", empty_memory()),
        "comparison": comparison.get("strategies", {}),
        "indexes": indexes,
        "build": build,
        "evaluationRun": dict(_eval_state),
        "compareRun": dict(_compare_state),
        "citeRun": dict(_cite_state),
        "scenarioRun": dict(_scenario_state),
        "corpusFiles": len(corpus_files),
        "evaluation": evaluation.get("summary", {}),
        "model": config["model"],
        "configured": bool(config["api_key"]),
        "reports": {
            name: (REPORTS_DIR / name).exists()
            for name in ("comparison.md", "query_demo.md", "evaluation.md")
        },
    }


def chunk_index_path(strategy: str) -> Path:
    if strategy not in {"fixed", "structural"}:
        raise ValueError("unknown strategy")
    return DATA_DIR / f"index_{strategy}.sqlite"


def chunks_payload(
    strategy: str,
    query: str,
    source: str,
    content_type: str,
    problems_only: bool,
    limit: int,
    offset: int,
) -> dict[str, object]:
    path = chunk_index_path(strategy)
    result: dict[str, object] = {
        "strategy": strategy,
        "items": [],
        "total": 0,
        "sources": [],
        "types": [],
        "missing": not path.exists(),
    }
    if not path.exists():
        return result
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        conditions = ["strategy = ?"]
        params: list[object] = [strategy]
        if source:
            conditions.append("source = ?")
            params.append(source)
        if content_type:
            conditions.append("content_type = ?")
            params.append(content_type)
        if query:
            conditions.append("content LIKE ?")
            params.append(f"%{query}%")
        if problems_only:
            conditions.append("reasons != '[]'")
        where = " AND ".join(conditions)
        total = connection.execute(
            f"SELECT count(*) FROM chunks WHERE {where}", params
        ).fetchone()[0]
        rows = connection.execute(
            f"""
            SELECT chunk_id, strategy, source, title, section, content_type,
                   chunk_index, char_start, char_end, char_count, token_count,
                   reasons, substr(content, 1, 360) AS preview
            FROM chunks
            WHERE {where}
            ORDER BY source, chunk_index
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        ).fetchall()
        result["items"] = [
            {
                **dict(row),
                "reasons": json.loads(row["reasons"] or "[]"),
            }
            for row in rows
        ]
        result["total"] = total
        result["sources"] = [
            row[0]
            for row in connection.execute(
                "SELECT DISTINCT source FROM chunks WHERE strategy = ? ORDER BY source",
                (strategy,),
            ).fetchall()
        ]
        result["types"] = [
            row[0]
            for row in connection.execute(
                "SELECT DISTINCT content_type FROM chunks WHERE strategy = ? ORDER BY content_type",
                (strategy,),
            ).fetchall()
        ]
    finally:
        connection.close()
    return result


def chunk_detail(strategy: str, chunk_id: str) -> dict[str, object] | None:
    path = chunk_index_path(strategy)
    if not path.exists():
        return None
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        row = connection.execute(
            """
            SELECT chunk_id, strategy, source, title, section, content_type,
                   chunk_index, char_start, char_end, char_count, token_count,
                   reasons, content
            FROM chunks WHERE strategy = ? AND chunk_id = ?
            """,
            (strategy, chunk_id),
        ).fetchone()
        if row is None:
            return None
        return {**dict(row), "reasons": json.loads(row["reasons"] or "[]")}
    finally:
        connection.close()


def reset_conversation() -> None:
    save_conversation(CONVERSATION_PATH, {"turns": [], "memory": empty_memory()})


def clear_chats() -> bool:
    with _scenario_lock:
        if _scenario_state["running"]:
            return False
        for path in (CONVERSATION_PATH, REPORTS_DIR / "day25_scenarios.json", REPORTS_DIR / "day25_scenarios.md"):
            if path.exists():
                path.unlink()
        _scenario_state.update({"running": False, "logs": "", "exitCode": None, "startedAt": None, "finishedAt": None, "error": ""})
        return True


def reset_artifacts() -> bool:
    with _build_lock:
        if _build_state["running"]:
            return False
        with _eval_lock:
            if _eval_state["running"]:
                return False
            with _compare_lock:
                if _compare_state["running"]:
                    return False
                with _cite_lock:
                    if _cite_state["running"]:
                        return False
                    with _scenario_lock:
                        if _scenario_state["running"]:
                            return False
                        for path in RESET_FILES:
                            if path.exists():
                                path.unlink()
            _build_state.update(
                {
                    "running": False,
                    "logs": "",
                    "exitCode": None,
                    "startedAt": None,
                    "finishedAt": None,
                    "error": "",
                }
            )
            _eval_state.update(
                {
                    "running": False,
                    "logs": "",
                    "exitCode": None,
                    "startedAt": None,
                    "finishedAt": None,
                    "error": "",
                }
            )
            with _compare_lock:
                _compare_state.update(
                    {
                        "running": False,
                        "logs": "",
                        "exitCode": None,
                        "startedAt": None,
                        "finishedAt": None,
                        "error": "",
                    }
                )
            return True


def append_log(line: str) -> None:
    with _build_lock:
        _build_state["logs"] = str(_build_state["logs"]) + line


def run_build() -> None:
    started = datetime.now(timezone.utc)
    with _build_lock:
        _build_state.update(
            {
                "running": True,
                "logs": "Запуск пайплайна...\n",
                "exitCode": None,
                "startedAt": started.isoformat(),
                "finishedAt": None,
                "error": "",
            }
        )

    env = os.environ.copy()
    env.update(
        {
            "PYTHONUNBUFFERED": "1",
            "PYTHONIOENCODING": "utf-8",
            "RAG_PROGRESS": "0",
            "TOKENIZERS_PARALLELISM": "false",
        }
    )
    try:
        process = subprocess.Popen(
            [sys.executable, "-u", "-m", "src.pipeline"],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
        )
        assert process.stdout is not None
        for line in process.stdout:
            append_log(line.replace("\r", "\n"))
        code = process.wait()
        with _build_lock:
            _build_state.update(
                {
                    "running": False,
                    "exitCode": code,
                    "finishedAt": datetime.now(timezone.utc).isoformat(),
                }
            )
            if code == 0:
                _build_state["logs"] = str(_build_state["logs"]) + "\nГотово.\n"
    except Exception as exc:  # pragma: no cover - защита фонового процесса
        with _build_lock:
            _build_state.update(
                {
                    "running": False,
                    "exitCode": -1,
                    "finishedAt": datetime.now(timezone.utc).isoformat(),
                    "error": str(exc),
                }
            )


def run_evaluation() -> None:
    started = datetime.now(timezone.utc)
    with _eval_lock:
        _eval_state.update(
            {
                "running": True,
                "logs": "Запуск оценки top-5...\n",
                "exitCode": None,
                "startedAt": started.isoformat(),
                "finishedAt": None,
                "error": "",
            }
        )
    env = os.environ.copy()
    env.update(
        {
            "PYTHONUNBUFFERED": "1",
            "PYTHONIOENCODING": "utf-8",
            "RAG_PROGRESS": "0",
            "TOKENIZERS_PARALLELISM": "false",
        }
    )
    try:
        process = subprocess.Popen(
            [sys.executable, "-u", "-m", "src.evaluate"],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
        )
        assert process.stdout is not None
        for line in process.stdout:
            with _eval_lock:
                _eval_state["logs"] = str(_eval_state["logs"]) + line.replace("\r", "\n")
        code = process.wait()
        with _eval_lock:
            _eval_state.update(
                {
                    "running": False,
                    "exitCode": code,
                    "finishedAt": datetime.now(timezone.utc).isoformat(),
                }
            )
            if code == 0:
                _eval_state["logs"] = str(_eval_state["logs"]) + "\nГотово.\n"
    except Exception as exc:  # pragma: no cover
        with _eval_lock:
            _eval_state.update(
                {
                    "running": False,
                    "exitCode": -1,
                    "finishedAt": datetime.now(timezone.utc).isoformat(),
                    "error": str(exc),
                }
            )


def run_comparison23() -> None:
    started = datetime.now(timezone.utc)
    with _compare_lock:
        _compare_state.update(
            {
                "running": True,
                "logs": "Запуск сравнения поиска...\n",
                "exitCode": None,
                "startedAt": started.isoformat(),
                "finishedAt": None,
                "error": "",
            }
        )
    env = os.environ.copy()
    env.update(
        {
            "PYTHONUNBUFFERED": "1",
            "PYTHONIOENCODING": "utf-8",
            "TOKENIZERS_PARALLELISM": "false",
        }
    )
    try:
        process = subprocess.Popen(
            [sys.executable, "-u", "-m", "src.compare23"],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
        )
        assert process.stdout is not None
        for line in process.stdout:
            with _compare_lock:
                _compare_state["logs"] = str(_compare_state["logs"]) + line.replace("\r", "\n")
        code = process.wait()
        with _compare_lock:
            _compare_state.update(
                {
                    "running": False,
                    "exitCode": code,
                    "finishedAt": datetime.now(timezone.utc).isoformat(),
                }
            )
            if code == 0:
                _compare_state["logs"] = str(_compare_state["logs"]) + "\nГотово.\n"
    except Exception as exc:  # pragma: no cover
        with _compare_lock:
            _compare_state.update(
                {
                    "running": False,
                    "exitCode": -1,
                    "finishedAt": datetime.now(timezone.utc).isoformat(),
                    "error": str(exc),
                }
            )


def run_citations() -> None:
    started = datetime.now(timezone.utc)
    with _cite_lock:
        _cite_state.update(
            {
                "running": True,
                "logs": "Запуск проверки цитат...\n",
                "exitCode": None,
                "startedAt": started.isoformat(),
                "finishedAt": None,
                "error": "",
            }
        )
    env = os.environ.copy()
    env.update({"PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "TOKENIZERS_PARALLELISM": "false"})
    try:
        process = subprocess.Popen(
            [sys.executable, "-u", "-m", "src.evaluate24"],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
        )
        assert process.stdout is not None
        for line in process.stdout:
            with _cite_lock:
                _cite_state["logs"] = str(_cite_state["logs"]) + line.replace("\r", "\n")
        code = process.wait()
        with _cite_lock:
            _cite_state.update(
                {
                    "running": False,
                    "exitCode": code,
                    "finishedAt": datetime.now(timezone.utc).isoformat(),
                }
            )
            if code == 0:
                _cite_state["logs"] = str(_cite_state["logs"]) + "\nГотово.\n"
    except Exception as exc:  # pragma: no cover
        with _cite_lock:
            _cite_state.update(
                {
                    "running": False,
                    "exitCode": -1,
                    "finishedAt": datetime.now(timezone.utc).isoformat(),
                    "error": str(exc),
                }
            )


def run_scenarios25() -> None:
    started = datetime.now(timezone.utc)
    with _scenario_lock:
        _scenario_state.update({"running": True, "logs": "Запуск сценариев...\\n", "exitCode": None, "startedAt": started.isoformat(), "finishedAt": None, "error": ""})
    env = os.environ.copy()
    env.update({"PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "TOKENIZERS_PARALLELISM": "false"})
    try:
        process = subprocess.Popen([sys.executable, "-u", "-m", "src.evaluate25"], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", bufsize=1, env=env)
        assert process.stdout is not None
        for line in process.stdout:
            with _scenario_lock:
                _scenario_state["logs"] = str(_scenario_state["logs"]) + line.replace("\\r", "\\n")
        code = process.wait()
        with _scenario_lock:
            _scenario_state.update({"running": False, "exitCode": code, "finishedAt": datetime.now(timezone.utc).isoformat()})
            if code == 0:
                _scenario_state["logs"] = str(_scenario_state["logs"]) + "\\nГотово.\\n"
    except Exception as exc:
        with _scenario_lock:
            _scenario_state.update({"running": False, "exitCode": -1, "finishedAt": datetime.now(timezone.utc).isoformat(), "error": str(exc)})


def chat_answer(payload: dict[str, object]) -> dict[str, object]:
    global _rag_model, _rag_client, _reranker
    message = str(payload.get("message", "")).strip()
    if not message:
        raise ValueError("сообщение пустое")
    use_rag = bool(payload.get("useRag", True))
    strategy = str(payload.get("strategy", "structural"))
    if strategy not in {"fixed", "structural"}:
        raise ValueError("unknown strategy")
    mode = str(payload.get("mode", "hybrid"))
    if mode not in {"vector", "vector_rerank", "hybrid", "rewrite_hybrid_rerank"}:
        raise ValueError("unknown search mode")
    try:
        top_k = max(1, min(int(payload.get("topK", 15)), 20))
    except (TypeError, ValueError) as exc:
        raise ValueError("invalid topK") from exc
    index_path = DATA_DIR / f"index_{strategy}.sqlite"
    if not index_path.exists():
        raise ValueError("Индекс не найден. Сначала постройте индексы.")
    history = payload.get("history") or []
    clean_history = []
    if isinstance(history, list):
        for item in history[-10:]:
            if not isinstance(item, dict):
                continue
            role = item.get("role")
            content = item.get("content")
            if role in {"user", "assistant"} and isinstance(content, str):
                clean_history.append({"role": role, "content": content[:4000]})
    conversation = load_conversation(CONVERSATION_PATH)
    stored_turns = conversation.get("turns", [])
    if not isinstance(stored_turns, list):
        stored_turns = []
    history = []
    for turn in stored_turns[-12:]:
        if isinstance(turn, dict):
            if turn.get("user"):
                history.append({"role": "user", "content": str(turn["user"])[:4000]})
            if turn.get("answer"):
                history.append({"role": "assistant", "content": str(turn["answer"])[:4000]})
    memory = conversation.get("memory") or empty_memory()
    with _rag_lock:
        if _rag_model is None:
            _rag_model = load_model()
        if _rag_client is None:
            _rag_client = DeepSeekClient()
        if not _rag_client.configured:
            raise LLMError("API-ключ DeepSeek не найден")
        if "rerank" in mode and _reranker is None:
            _reranker = CrossEncoder("cross-encoder/mmarco-mMiniLMv2-L12-H384-v1")
        result = answer_turn(
            message,
            history,
            memory,
            _rag_model,
            _rag_client,
            index_path,
            strategy=strategy,
            top_k=top_k,
            mode=mode,
            reranker=_reranker,
        )
        result["id"] = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f")
        result["createdAt"] = datetime.now(timezone.utc).isoformat()
        stored_turns.append(
            {
                "id": result["id"],
                "user": message,
                "answer": result.get("answer", ""),
                "citations": result.get("citations", []),
                "insufficient": result.get("insufficient", False),
                "originalQuestion": result.get("originalQuestion", message),
                "resolvedQuestion": result.get("resolvedQuestion", message),
                "memory": result.get("memory", memory),
                "trace": {
                    "memoryBefore": memory,
                    "memoryAfter": result.get("memory", memory),
                    "memoryUpdate": result.get("memoryTrace"),
                    "originalQuestion": result.get("originalQuestion", message),
                    "resolvedQuestion": result.get("resolvedQuestion", message),
                    "retrieval": result.get("retrieval"),
                    "request": result.get("request"),
                    "response": result.get("response"),
                    "citations": result.get("citations", []),
                    "insufficient": result.get("insufficient", False),
                },
                "createdAt": result["createdAt"],
            }
        )
        conversation["turns"] = stored_turns
        conversation["memory"] = result.get("memory", memory)
        save_conversation(CONVERSATION_PATH, conversation)
        return result


class Handler(BaseHTTPRequestHandler):
    server_version = "Day25Memory/1.0"

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self.send_file(WEB_DIR / "index.html", "text/html; charset=utf-8")
        elif parsed.path == "/api/state":
            self.send_json(current_state())
        elif parsed.path == "/api/build":
            with _build_lock:
                self.send_json(dict(_build_state))
        elif parsed.path == "/api/report":
            name = parse_qs(parsed.query).get("name", [""])[0]
            self.send_report(name)
        elif parsed.path == "/api/chunks":
            self.send_chunks(parsed.query)
        elif parsed.path == "/api/chunk":
            self.send_chunk(parsed.query)
        elif parsed.path == "/api/evaluate":
            with _eval_lock:
                self.send_json(dict(_eval_state))
        elif parsed.path == "/api/evaluation":
            data = read_json(REPORTS_DIR / "evaluation.json") or {}
            self.send_json(data)
        elif parsed.path == "/api/compare23":
            with _compare_lock:
                self.send_json(dict(_compare_state))
        elif parsed.path == "/api/comparison23":
            data = read_json(REPORTS_DIR / "day23_comparison.json") or {}
            self.send_json(data)
        elif parsed.path == "/api/citations24":
            with _cite_lock:
                self.send_json(dict(_cite_state))
        elif parsed.path == "/api/evaluation24":
            data = read_json(REPORTS_DIR / "day24_eval.json") or {}
            self.send_json(data)
        elif parsed.path == "/api/scenarios25":
            with _scenario_lock:
                self.send_json(dict(_scenario_state))
        elif parsed.path == "/api/scenarios25/result":
            data = read_json(REPORTS_DIR / "day25_scenarios.json") or {}
            self.send_json(data)
        elif parsed.path == "/healthz":
            self.send_json({"status": "ok"})
        else:
            self.send_error(HTTPStatus.NOT_FOUND, "not found")

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/build":
            with _build_lock:
                running = bool(_build_state["running"])
            if running:
                self.send_json({"running": True, "message": "Сборка уже идёт"}, HTTPStatus.CONFLICT)
                return
            threading.Thread(target=run_build, daemon=True).start()
            self.send_json({"running": True})
            return
        if parsed.path == "/api/evaluate":
            with _eval_lock:
                running = bool(_eval_state["running"])
            if running:
                self.send_json({"running": True, "message": "Оценка уже идёт"}, HTTPStatus.CONFLICT)
                return
            threading.Thread(target=run_evaluation, daemon=True).start()
            self.send_json({"running": True})
            return
        if parsed.path == "/api/compare23":
            with _compare_lock:
                running = bool(_compare_state["running"])
            if running:
                self.send_json({"running": True, "message": "Сравнение уже идёт"}, HTTPStatus.CONFLICT)
                return
            threading.Thread(target=run_comparison23, daemon=True).start()
            self.send_json({"running": True})
            return
        if parsed.path == "/api/citations24":
            with _cite_lock:
                running = bool(_cite_state["running"])
            if running:
                self.send_json({"running": True, "message": "Проверка цитат уже идёт"}, HTTPStatus.CONFLICT)
                return
            threading.Thread(target=run_citations, daemon=True).start()
            self.send_json({"running": True})
            return
        if parsed.path == "/api/scenarios25":
            with _scenario_lock:
                running = bool(_scenario_state["running"])
            if running:
                self.send_json({"running": True, "message": "Сценарии уже идут"}, HTTPStatus.CONFLICT)
                return
            threading.Thread(target=run_scenarios25, daemon=True).start()
            self.send_json({"running": True})
            return
        if parsed.path == "/api/chat":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(min(length, 1 << 20))
                payload = json.loads(body.decode("utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("JSON object expected")
                result = chat_answer(payload)
                self.send_json(result)
            except json.JSONDecodeError:
                self.send_json({"error": "invalid JSON"}, HTTPStatus.BAD_REQUEST)
            except ValueError as exc:
                self.send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            except LLMError as exc:
                self.send_json({"error": str(exc)}, HTTPStatus.BAD_GATEWAY)
            except Exception as exc:  # pragma: no cover - защита HTTP-обработчика
                self.send_json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
            return
        if parsed.path == "/api/conversation/reset":
            reset_conversation()
            self.send_json({"status": "ok"})
            return
        if parsed.path == "/api/clear-chats":
            if not clear_chats():
                self.send_json({"error": "Нельзя очистить, пока идут сценарии"}, HTTPStatus.CONFLICT)
                return
            self.send_json({"status": "ok"})
            return
        if parsed.path == "/api/reset":
            if not reset_artifacts():
                self.send_json(
                    {"error": "Нельзя очистить, пока идёт сборка"},
                    HTTPStatus.CONFLICT,
                )
                return
            self.send_json({"status": "ok"})
            return
        self.send_error(HTTPStatus.NOT_FOUND, "not found")

    def send_chunks(self, query_string: str) -> None:
        params = parse_qs(query_string)
        strategy = params.get("strategy", ["structural"])[0]
        if strategy not in {"fixed", "structural"}:
            self.send_json({"error": "unknown strategy"}, HTTPStatus.BAD_REQUEST)
            return
        try:
            limit = max(1, min(int(params.get("limit", ["60"])[0]), 200))
            offset = max(0, int(params.get("offset", ["0"])[0]))
        except ValueError:
            self.send_json({"error": "invalid limit/offset"}, HTTPStatus.BAD_REQUEST)
            return
        problems = params.get("problems", ["0"])[0].lower() in {"1", "true", "on"}
        payload = chunks_payload(
            strategy=strategy,
            query=params.get("q", [""])[0].strip(),
            source=params.get("source", [""])[0],
            content_type=params.get("type", [""])[0],
            problems_only=problems,
            limit=limit,
            offset=offset,
        )
        self.send_json(payload)

    def send_chunk(self, query_string: str) -> None:
        params = parse_qs(query_string)
        strategy = params.get("strategy", ["structural"])[0]
        chunk_id = params.get("id", [""])[0]
        if strategy not in {"fixed", "structural"} or not chunk_id:
            self.send_json({"error": "strategy and id are required"}, HTTPStatus.BAD_REQUEST)
            return
        detail = chunk_detail(strategy, chunk_id)
        if detail is None:
            self.send_json({"error": "chunk not found"}, HTTPStatus.NOT_FOUND)
            return
        self.send_json(detail)

    def send_json(self, payload: object, status: HTTPStatus = HTTPStatus.OK) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def send_file(self, path: Path, content_type: str) -> None:
        if not path.exists():
            self.send_error(HTTPStatus.NOT_FOUND, "file not found")
            return
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def send_report(self, name: str) -> None:
        if name not in BUILD_REPORTS:
            self.send_error(HTTPStatus.BAD_REQUEST, "report not allowed")
            return
        path = REPORTS_DIR / name
        if not path.exists():
            self.send_json({"error": "Отчёт ещё не создан"}, HTTPStatus.NOT_FOUND)
            return
        content = path.read_text(encoding="utf-8")
        self.send_json({"name": name, "content": content, "html": MARKDOWN.render(content)})

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"{self.address_string()} - {fmt % args}")


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Веб-интерфейс RAG Day 25")
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8095")))
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Day 25 UI: http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()