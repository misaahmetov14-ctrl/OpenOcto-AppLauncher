"""Воспроизведение с ПОЛНЫМ набором инструментов приложения и реальной историей.

Сравниваем две пробы:
  A) реальная история переписки из базы + «открой калькулятор»
  B) та же просьба без истории

Если A не вызывает инструмент, а B вызывает — виновата история: модель
подражает своим прошлым ответам «открыто!», где вызова не было.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from openai import AsyncOpenAI

from openocto.config import load_config
from openocto.history import HistoryStore
from openocto.mcp_client import MCPClientRegistry, MCPServerStore, MCPSecretsStore
from openocto.skills import build_default_registry

PROMPT_PATH = Path.home() / "openocto" / "personas" / "octo" / "system_prompt.md"
BASE_URL = "http://localhost:11434/v1"
MODEL = "qwen2.5:7b"


def load_history(limit: int = 20) -> list[dict[str, str]]:
    history = HistoryStore()
    rows = history._conn.execute(
        "SELECT role, content FROM messages ORDER BY id DESC LIMIT ?", (limit,)
    ).fetchall()
    return [{"role": row[0], "content": row[1]} for row in reversed(rows)]


async def probe(label, messages, system, skills, client) -> bool:
    print(f"\n=== {label} ===")
    full = [{"role": "system", "content": system}, *messages]
    response = await client.chat.completions.create(
        model=MODEL, messages=full, tools=skills.openai_tools()
    )
    message = response.choices[0].message
    calls = message.tool_calls or []
    print(f"  сообщений в запросе: {len(full)}, инструментов: {len(skills)}")
    print(f"  tool_calls: {len(calls)}")
    for call in calls:
        print(f"  -> {call.function.name}({call.function.arguments})")
    print(f"  текст: {(message.content or '')[:200]!r}")
    if calls:
        args = json.loads(calls[0].function.arguments or "{}")
        result = await skills.call(calls[0].function.name, args)
        print(f"  результат: {result[:200]!r}")
    return bool(calls)


async def main() -> int:
    prompt = PROMPT_PATH.read_text(encoding="utf-8")
    client = AsyncOpenAI(base_url=BASE_URL, api_key="not-needed")

    config = load_config()
    skills = build_default_registry(config.skills)
    history = HistoryStore()
    store = MCPServerStore(history._conn)
    registry = MCPClientRegistry(store, MCPSecretsStore(), skills, connect_timeout=20.0)

    try:
        await registry.start()
        print(f"встроенных скиллов: {len(skills) - 4}, всего: {len(skills)}")
        print("имена:", skills.names())

        past = load_history(20)
        # История заканчивается нашим новым вопросом.
        with_history = past + [{"role": "user", "content": "открой калькулятор"}]
        without_history = [{"role": "user", "content": "открой калькулятор"}]

        a = await probe("A. реальная история + просьба", with_history, prompt, skills, client)
        b = await probe("B. без истории", without_history, prompt, skills, client)
        print(f"\nитог: A={a}, B={b}")
        return 0
    finally:
        await registry.stop()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
