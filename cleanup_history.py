"""Очистка истории персонажа octo с предварительным бэкапом базы.

Удаляет сообщения (и производные сводки, иначе они останутся висеть без
родительских строк), затем перестраивает поисковый индекс FTS5.

    C:\\Users\\user\\openocto\\.venv\\Scripts\\python.exe cleanup_history.py
"""

from __future__ import annotations

import sqlite3
import sys
from datetime import datetime
from pathlib import Path

DB = Path.home() / ".openocto" / "history.db"
PERSONA = "octo"


def main() -> int:
    if not DB.is_file():
        print(f"[fail] база не найдена: {DB}")
        return 1

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = DB.with_name(f"history.db.bak-{stamp}")

    # Согласованный бэкап: sqlite3.backup учитывает WAL, простое копирование — нет.
    with sqlite3.connect(str(DB)) as src, sqlite3.connect(str(backup)) as dst:
        src.backup(dst)
    print(f"[ok] бэкап: {backup} ({backup.stat().st_size} байт)")

    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row
    before = conn.execute(
        "SELECT COUNT(*) FROM messages WHERE persona = ?", (PERSONA,)
    ).fetchone()[0]
    summaries_before = conn.execute(
        "SELECT COUNT(*) FROM conversation_summaries WHERE persona = ?", (PERSONA,)
    ).fetchone()[0]
    print(f"до очистки: сообщений {before}, сводок {summaries_before}")

    conn.execute("DELETE FROM messages WHERE persona = ?", (PERSONA,))
    conn.execute("DELETE FROM conversation_summaries WHERE persona = ?", (PERSONA,))
    # Внешняя content-таблица FTS не чистится автоматически — перестраиваем.
    try:
        conn.execute("INSERT INTO messages_fts(messages_fts) VALUES('rebuild')")
        fts_note = "поисковый индекс перестроен"
    except sqlite3.OperationalError as exc:
        fts_note = f"индекс не перестроен ({exc})"
    conn.commit()

    after = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
    print(f"[ok] удалено {before} сообщений, сводок {summaries_before}")
    print(f"[ok] {fts_note}; всего сообщений в базе осталось: {after}")
    conn.close()
    print(f"\nоткат при необходимости: copy /Y \"{backup}\" \"{DB}\"")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
