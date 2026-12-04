"""Проверка «как в OpenOcto»: реальный реестр MCP-клиентов на реальной базе.

Поднимает MCPClientRegistry тем же кодом, что и приложение: читает запись
applauncher из ~/.openocto/history.db, запускает stdio-процесс, регистрирует
инструменты и обновляет last_status. Ничего не мокается.

    C:\\Users\\user\\openocto\\.venv\\Scripts\\python.exe test_registry.py
"""

from __future__ import annotations

import asyncio
import sys

from openocto.history import HistoryStore
from openocto.mcp_client import MCPClientRegistry, MCPServerStore, MCPSecretsStore
from openocto.skills.base import SkillRegistry


async def main() -> int:
    history = HistoryStore()
    store = MCPServerStore(history._conn)
    secrets = MCPSecretsStore()
    skills = SkillRegistry()

    row = store.get_by_name("applauncher")
    if not row:
        print("[fail] в базе нет сервера 'applauncher' — сначала register_server.py")
        return 1

    registry = MCPClientRegistry(store, secrets, skills, connect_timeout=20.0)
    try:
        await registry.start()
        status = registry.get_status(row["id"])
        print(f"[status] {status}")

        names = registry.all_tool_names()
        print(f"[tools] {names}")
        if not status["connected"] or status["tool_count"] == 0:
            print(f"[fail] не подключился: {status.get('last_error')}")
            return 1

        skill = skills.get("applauncher__open_application")
        if skill is None:
            print("[fail] инструмент не зарегистрирован в SkillRegistry")
            return 1

        answer = await skill.execute(app="блокнот")
        print(f"[call] open_application('блокнот') -> {answer}")
        return 0
    finally:
        await registry.stop()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
