"""Регистрация AppLauncher в базе OpenOcto (mcp_servers).

Запускать интерпретатором OpenOcto. Приложение при этом должно быть закрыто:
иначе база может быть занята, а список серверов читается при старте.

    C:\\Users\\user\\openocto\\.venv\\Scripts\\python.exe register_server.py
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

DB = Path.home() / ".openocto" / "history.db"
PYTHON = r"C:\Users\user\openocto\.venv\Scripts\python.exe"
SERVER = r"C:\Users\user\MCP_desktop\mcp_app_launcher\server.py"
NAME = "applauncher"


def main() -> int:
    if not DB.is_file():
        print(f"[fail] база не найдена: {DB}")
        return 1
    if not Path(SERVER).is_file():
        print(f"[fail] сервер не найден: {SERVER}")
        return 1

    args_json = json.dumps([SERVER])
    with sqlite3.connect(str(DB)) as conn:
        conn.execute(
            """
            INSERT INTO mcp_servers
                (name, url, transport, command, args_json,
                 tool_allowlist_json, enabled)
            VALUES (?, '', 'stdio', ?, ?, '[]', 1)
            ON CONFLICT(name) DO UPDATE SET
                url = '',
                transport = 'stdio',
                command = excluded.command,
                args_json = excluded.args_json,
                enabled = 1,
                updated_at = datetime('now')
            """,
            (NAME, PYTHON, args_json),
        )
        conn.commit()
        row = conn.execute(
            "SELECT id, name, transport, command, args_json, enabled "
            "FROM mcp_servers WHERE name = ?",
            (NAME,),
        ).fetchone()

    print("[ok] запись в базе:")
    print(f"     id={row[0]} name={row[1]} transport={row[2]} enabled={row[5]}")
    print(f"     command={row[3]}")
    print(f"     args={row[4]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
