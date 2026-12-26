"""Strict JSON boundary and an OpenAI-compatible adapter (no network on import)."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path


# Shared within a process: concurrent stock workers must not each use an
# independent timer. Not a cross-process/provider quota guarantee.
_RATE_LOCK = threading.Lock()
_LAST_REQUEST = 0.0


class LLM:
    def __init__(self, model: str | None = None, base_url: str | None = None,
                 api_key: str | None = None, min_interval: float = 0.5,
                 temperature: float | None = None, seed: int | None = None,
                 log_dir: Path | None = None):
        from dotenv import load_dotenv
        from openai import OpenAI, APIStatusError, APIConnectionError, APITimeoutError
        load_dotenv(Path(__file__).resolve().parent / ".env")
        self.model = model or os.getenv("LLM_MODEL", "deepseek-chat")
        self.client = OpenAI(base_url=base_url or os.getenv("LLM_BASE_URL"),
                             api_key=api_key or os.getenv("LLM_API_KEY"),
                             timeout=180, max_retries=0)
        self.retry_status = APIStatusError
        self.retry_transport = (APIConnectionError, APITimeoutError)
        self.min_interval, self.temperature, self.seed = min_interval, temperature, seed
        self.log_dir = log_dir
        self.usage = dict(calls=0, requests=0, failures=0, prompt_tokens=0, completion_tokens=0)

    def _wait_turn(self):
        global _LAST_REQUEST
        with _RATE_LOCK:
            delay = _LAST_REQUEST + self.min_interval - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            _LAST_REQUEST = time.monotonic()

    def chat(self, messages: list[dict], json_mode: bool = True, tag: str = "", retries: int = 4) -> str:
        kwargs = dict(model=self.model, messages=messages)
        if self.temperature is not None:
            kwargs["temperature"] = self.temperature
        if self.seed is not None:
            kwargs["seed"] = self.seed
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        for attempt in range(retries + 1):
            self._wait_turn()
            self.usage["requests"] += 1
            try:
                resp = self.client.chat.completions.create(**kwargs)
            except self.retry_status as exc:
                self.usage["failures"] += 1
                detail = str(getattr(exc, "body", "")).lower()
                if (exc.status_code == 400 and "response_format" in kwargs
                        and ("response_format" in detail or "json mode" in detail) and attempt < retries):
                    kwargs.pop("response_format")
                    continue
                if exc.status_code not in (408, 429, 500, 502, 503, 504) or attempt == retries:
                    raise
            except self.retry_transport:
                self.usage["failures"] += 1
                if attempt == retries:
                    raise
            else:
                break
            time.sleep(min(60, 2 ** attempt * 3))
        text = resp.choices[0].message.content or ""
        u = resp.usage
        self.usage["calls"] += 1
        if u:
            self.usage["prompt_tokens"] += u.prompt_tokens or 0
            self.usage["completion_tokens"] += u.completion_tokens or 0
        if self.log_dir:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            # Store only prompt/response, and never HTTP headers or credentials.
            # Exclusive create prevents log collision after a checkpoint resume.
            stems = re.sub(r"[^A-Za-z0-9_-]", "_", tag)[:80]
            name = f"{time.time_ns()}{'-' + stems if stems else ''}.json"
            with (self.log_dir / name).open("x", encoding="utf-8") as out:
                json.dump({"request": messages, "reply": text, "model": self.model,
                           "json_mode_sent": "response_format" in kwargs,
                           "system_fingerprint": getattr(resp, "system_fingerprint", None)},
                          out, ensure_ascii=False, indent=1)
        return text


def parse_json(text: str) -> dict:
    """Require one JSON object; optionally accept an enclosing markdown fence."""
    if not isinstance(text, str):
        raise ValueError("model response must be text")
    text = text.strip()
    fenced = re.fullmatch(r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n```", text, re.DOTALL | re.IGNORECASE)
    if fenced:
        text = fenced.group(1)

    def reject_constant(_):
        raise ValueError("non-finite JSON constant")

    def pairs(items):
        obj = {}
        for key, value in items:
            if key in obj:
                raise ValueError("duplicate JSON key")
            obj[key] = value
        return obj

    obj = json.loads(text, parse_constant=reject_constant, object_pairs_hook=pairs)
    if not isinstance(obj, dict):
        raise ValueError("model response must be one JSON object")
    return obj


if __name__ == "__main__":
    llm = LLM()
    print(llm.model, "->", llm.chat([{"role": "user", "content": '只返回 JSON：{"ok": true}'}]))
