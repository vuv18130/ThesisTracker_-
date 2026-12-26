"""Minimal OpenAI-compatible chat client with rate limiting, retries and request logging."""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI, APIStatusError, APIConnectionError, APITimeoutError

load_dotenv(Path(__file__).resolve().parent / ".env")


_lock = threading.Lock()
_last = 0.0


class LLM:
    def __init__(self, model: str | None = None, base_url: str | None = None,
                 api_key: str | None = None, min_interval: float = 0.5,
                 temperature: float | None = None, log_dir: Path | None = None):
        self.model = model or os.getenv("LLM_MODEL", "deepseek-chat")
        self.client = OpenAI(base_url=base_url or os.getenv("LLM_BASE_URL"),
                             api_key=api_key or os.getenv("LLM_API_KEY"), timeout=180, max_retries=0)
        self.min_interval = min_interval
        self.temperature = temperature
        self.log_dir = log_dir
        self.usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0}

    def _wait_turn(self):
        global _last
        with _lock:
            delay = _last + self.min_interval - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            _last = time.monotonic()

    def chat(self, messages: list[dict], json_mode: bool = True, tag: str = "", retries: int = 4) -> str:
        kwargs = dict(model=self.model, messages=messages)
        if self.temperature is not None:
            kwargs["temperature"] = self.temperature
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        for attempt in range(retries + 1):
            self._wait_turn()
            try:
                resp = self.client.chat.completions.create(**kwargs)
                break
            except APIStatusError as exc:
                if exc.status_code == 400 and attempt < retries and json_mode and "response_format" in kwargs:
                    kwargs.pop("response_format")  # server without JSON mode: rely on prompt
                    continue
                if exc.status_code not in (408, 429, 500, 502, 503, 504) or attempt == retries:
                    raise
            except (APIConnectionError, APITimeoutError):
                if attempt == retries:
                    raise
            time.sleep(min(60, 2 ** attempt * 3))
        text = resp.choices[0].message.content or ""
        u = resp.usage
        self.usage["calls"] += 1
        if u:
            self.usage["prompt_tokens"] += u.prompt_tokens or 0
            self.usage["completion_tokens"] += u.completion_tokens or 0
        if self.log_dir:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            n = self.usage["calls"]
            (self.log_dir / f"{n:05d}{'-' + tag if tag else ''}.json").write_text(
                json.dumps({"request": messages, "reply": text, "model": self.model},
                           ensure_ascii=False, indent=1), "utf-8")
        return text


def parse_json(text: str) -> dict:
    """Parse a JSON object from model output, tolerating code fences or leading prose."""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0]
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start:end + 1])
        raise


if __name__ == "__main__":
    llm = LLM()
    print(llm.model, "->", llm.chat([{"role": "user", "content": '只返回 JSON：{"ok": true}'}]))
