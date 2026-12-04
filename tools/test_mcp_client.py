"""Интеграционный тест: наш сервер + НАСТОЯЩИЙ клиент OpenOcto.

Используется openocto.mcp_client.client.MCPStdioClient — тот самый класс,
которым OpenOcto подключается к stdio-серверам. Если этот тест проходит,
значит в OpenOcto сервер тоже подключится.

    python test_mcp_client.py
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from openocto.mcp_client.client import MCPStdioClient

PYTHON = os.environ.get(
    "APPLAUNCHER_PYTHON", r"C:\Users\user\openocto\.venv\Scripts\python.exe"
)
# По умолчанию тестируем развёрнутую копию, иначе — ту, что рядом с тестом.
_DEPLOYED = Path(r"C:\Users\user\MCP_desktop\mcp_app_launcher\server.py")
_LOCAL = Path(__file__).with_name("server.py")
SERVER = os.environ.get(
    "APPLAUNCHER_SERVER", str(_DEPLOYED if _DEPLOYED.is_file() else _LOCAL)
)


async def main() -> int:
    client = MCPStdioClient("applauncher", PYTHON, args=[SERVER], timeout=20.0)
    try:
        await client.connect()
        print("[ok] handshake выполнен")

        tools = await client.list_tools()
        print(f"[ok] инструментов: {len(tools)}")
        for tool in tools:
            schema = tool.get("inputSchema") or {}
            props = ", ".join(schema.get("properties", {})) or "-"
            required = ", ".join(schema.get("required", [])) or "-"
            print(f"     - {tool['name']}({props}) required=[{required}]")
            print(f"       {tool.get('description', '')[:90]}")

        result = await client.call_tool("list_applications", {"filter": "tele"})
        text = " ".join(
            item.get("text", "") for item in result.get("content", []) if isinstance(item, dict)
        )
        print(f"[ok] list_applications -> {text[:160]}")

        result = await client.call_tool("open_application", {"app": "калькулятор"})
        text = " ".join(
            item.get("text", "") for item in result.get("content", []) if isinstance(item, dict)
        )
        print(f"[ok] open_application -> {text[:160]}")

        result = await client.call_tool("open_application", {"app": 'calc" & whoami'})
        text = " ".join(
            item.get("text", "") for item in result.get("content", []) if isinstance(item, dict)
        )
        print(f"[safe] инъекция -> {text[:160]}")
        return 0
    except Exception as exc:  # noqa: BLE001 - показываем любую ошибку целиком
        print(f"[FAIL] {type(exc).__name__}: {exc}")
        return 1
    finally:
        await client.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
