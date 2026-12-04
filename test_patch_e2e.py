"""Сквозная проверка патча OpenOcto.

  1. БД: трасса сохраняется и разворачивается в протокол;
  2. обычная выборка (для UI) не изменилась — id/created_at на месте;
  3. роутер + живая модель: вызов инструмента фиксируется в last_tool_trace;
  4. второй запрос с такой историей СНОВА вызывает инструмент (главное);
  5. конвертер для Anthropic не падает на этих сообщениях.
"""

from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

from openocto.ai.openai_compat import OpenAICompatBackend
from openocto.ai.router import AIRouter
from openocto.config import load_config
from openocto.history import HistoryStore
from openocto.mcp_client import MCPClientRegistry, MCPServerStore, MCPSecretsStore
from openocto.skills import build_default_registry

TRACE = [{
    "id": "call_test_1",
    "name": "applauncher__open_application",
    "arguments": '{"app": "калькулятор"}',
    "result": "Запущено: calc",
}]


async def main() -> int:
    config = load_config()
    failures: list[str] = []

    with tempfile.TemporaryDirectory() as tmp:
        store = HistoryStore(Path(tmp) / "test.db")
        uid = store.create_user(name="test") if hasattr(store, "create_user") else 1
        persona = "octo"

        print("=== 1. сохранение и разворачивание трассы ===")
        store.add_message(uid, persona, "user", "открой калькулятор")
        store.add_message(
            uid, persona, "assistant", "Калькулятор открыт!",
            tool_trace=TRACE,
        )
        expanded = store.get_recent_messages(uid, persona, expand_tools=True)
        kinds = [m["role"] for m in expanded]
        print(f"  роли: {kinds}")
        if kinds != ["user", "assistant", "tool", "assistant"]:
            failures.append(f"неожиданная структура: {kinds}")
        if "tool_calls" not in expanded[1]:
            failures.append("у assistant нет tool_calls")
        if expanded[2].get("tool_call_id") != "call_test_1":
            failures.append("tool_call_id не совпадает")

        print("=== 2. обычная выборка для UI не изменилась ===")
        plain = store.get_recent_messages(uid, persona)
        print(f"  строк: {len(plain)}, ключи: {sorted(plain[0])}")
        if len(plain) != 2:
            failures.append("UI-выборка развернула трассу — не должна")
        if "tool_trace_json" in plain[0]:
            failures.append("в UI-выборку просочилась колонка трассы")

        print("=== 3. конвертер Anthropic ===")
        from openocto.ai.claude import _to_anthropic_messages
        converted = _to_anthropic_messages(expanded)
        print(f"  блоков: {[m['role'] for m in converted]}")
        if not any(
            isinstance(m.get("content"), list)
            and any(b.get("type") == "tool_use" for b in m["content"] if isinstance(b, dict))
            for m in converted
        ):
            failures.append("tool_calls не превратились в tool_use")
        store._conn.close()  # Windows: файл БД держится, пока соединение открыто

    print("=== 4. живая модель: первый запрос ===")
    skills = build_default_registry(config.skills)
    history_db = HistoryStore()
    mcp_store = MCPServerStore(history_db._conn)
    registry = MCPClientRegistry(mcp_store, MCPSecretsStore(), skills, connect_timeout=20.0)
    router = AIRouter(config.ai)
    try:
        await registry.start()
        first = await router.send(
            "открой калькулятор", [], "You are a helpful assistant.", skills=skills,
        )
        trace = router.last_tool_trace
        print(f"  ответ: {first[:60]!r}")
        print(f"  трасса: {trace}")
        if not trace:
            failures.append("роутер не записал трассу вызова")

        print("=== 5. второй запрос с трассой в истории ===")
        second_history = [
            {"role": "user", "content": "открой калькулятор"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{
                    "id": trace[0]["id"] if trace else "c1",
                    "type": "function",
                    "function": {
                        "name": trace[0]["name"] if trace else "applauncher__open_application",
                        "arguments": trace[0]["arguments"] if trace else '{"app":"калькулятор"}',
                    },
                }],
            },
            {"role": "tool", "tool_call_id": trace[0]["id"] if trace else "c1",
             "content": trace[0]["result"] if trace else "Запущено: calc"},
            {"role": "assistant", "content": first},
        ]
        second = await router.send(
            "открой блокнот", second_history, "You are a helpful assistant.", skills=skills,
        )
        print(f"  ответ: {second[:60]!r}")
        print(f"  трасса: {router.last_tool_trace}")
        if not router.last_tool_trace:
            failures.append("со трассой в истории модель НЕ вызвала инструмент")
    finally:
        await registry.stop()

    print()
    if failures:
        for item in failures:
            print(f"[FAIL] {item}")
        return 1
    print("[ok] все проверки патча пройдены")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
