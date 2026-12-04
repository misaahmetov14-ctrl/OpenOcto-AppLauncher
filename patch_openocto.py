"""Патч OpenOcto: сохранять и проигрывать трассу вызовов инструментов.

Зачем: OpenOcto пишет в историю только финальный текст ответа. Модель видит
«попросили — сказал что открыл» и перестаёт вызывать инструменты, начиная
выдумывать результат. Если в истории есть настоящий tool_call, модель снова
вызывает инструмент (проверено: 2/2 против 0/4).

Что делает патч:
  1. колонка messages.tool_trace_json + миграция;
  2. add_message(..., tool_trace=[...]);
  3. бэкенды собирают трассу в self.last_tool_trace, роутер её пробрасывает;
  4. история с expand_tools=True разворачивает трассу в протокол
     (assistant tool_calls -> tool -> assistant text);
  5. Claude-бэкенд конвертирует такие сообщения в блочный формат Anthropic.

Все замены проверяются на уникальность. Перед записью — бэкап *.bak.

    C:\\Users\\user\\openocto\\.venv\\Scripts\\python.exe patch_openocto.py --apply
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(r"C:\Users\user\openocto\openocto")

# (файл, старое, новое)
EDITS: list[tuple[str, str, str]] = []


def edit(rel: str, old: str, new: str) -> None:
    EDITS.append((rel, old, new))


# ── history.py ───────────────────────────────────────────────────────────────
edit(
    "history.py",
    "        self._migrate_mcp_servers()\n        self._init_fts()",
    "        self._migrate_mcp_servers()\n        self._migrate_tool_trace()\n        self._init_fts()",
)

edit(
    "history.py",
    "    def _init_fts(self) -> None:",
    '''    def _migrate_tool_trace(self) -> None:
        """Add the tool-call trace column to ``messages`` (idempotent).

        The trace records which tools the model actually called during a
        turn.  Without it the history reads as "asked — said it is done",
        and small models learn to skip the tool and just claim success.
        Replaying the real calls keeps the tool-use pattern in context.
        """
        existing = {
            row[1] for row in self._conn.execute("PRAGMA table_info(messages)").fetchall()
        }
        if "tool_trace_json" not in existing:
            self._conn.execute("ALTER TABLE messages ADD COLUMN tool_trace_json TEXT")
        self._conn.commit()

    def _init_fts(self) -> None:''',
)

edit(
    "history.py",
    '''    def add_message(
        self,
        user_id: int,
        persona: str,
        role: str,
        content: str,
        language: str | None = None,
        backend: str | None = None,
    ) -> int:
        """Append a message and return its id."""
        cur = self._conn.execute(
            "INSERT INTO messages (user_id, persona, role, content, language, backend) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, persona, role, content, language, backend),
        )''',
    '''    def add_message(
        self,
        user_id: int,
        persona: str,
        role: str,
        content: str,
        language: str | None = None,
        backend: str | None = None,
        tool_trace: list[dict[str, Any]] | None = None,
    ) -> int:
        """Append a message and return its id.

        ``tool_trace`` records the tool calls the model made during this
        turn, so the next request can show the model how it used tools
        instead of only the text claim.
        """
        trace_json = json.dumps(tool_trace, ensure_ascii=False) if tool_trace else None
        cur = self._conn.execute(
            "INSERT INTO messages "
            "(user_id, persona, role, content, language, backend, tool_trace_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (user_id, persona, role, content, language, backend, trace_json),
        )''',
)

edit(
    "history.py",
    '''    def get_recent_messages(
        self, user_id: int, persona: str, limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Return last *limit* messages for user+persona, oldest-first.

        Returns dicts with id, role, content, created_at — ready for AI
        backends (which only read role+content) and for the web UI.
        """
        rows = self._conn.execute(
            "SELECT id, role, content, created_at FROM ("
            "  SELECT role, content, created_at, id FROM messages "
            "  WHERE user_id = ? AND persona = ? "
            "  ORDER BY id DESC LIMIT ?"
            ") sub ORDER BY id ASC",
            (user_id, persona, limit * 2),  # limit is in turns, *2 for messages
        ).fetchall()
        return [
            {"id": r["id"], "role": r["role"], "content": r["content"], "created_at": r["created_at"]}
            for r in rows
        ]''',
    '''    def get_recent_messages(
        self, user_id: int, persona: str, limit: int = 20, *,
        expand_tools: bool = False,
    ) -> list[dict[str, Any]]:
        """Return last *limit* messages for user+persona, oldest-first.

        Returns dicts with id, role, content, created_at — ready for the
        web UI.  With ``expand_tools=True`` an assistant row that carries a
        tool trace is expanded into the canonical protocol form
        (assistant tool_calls -> tool results -> assistant text), so the
        model sees its own tool usage in context instead of only the final
        claim — that is what stops small models from skipping the tool.

        One stored row may expand into several protocol messages, so the
        returned list can be longer than *limit*.
        """
        rows = self._conn.execute(
            "SELECT id, role, content, created_at, tool_trace_json FROM ("
            "  SELECT role, content, created_at, id, tool_trace_json FROM messages "
            "  WHERE user_id = ? AND persona = ? "
            "  ORDER BY id DESC LIMIT ?"
            ") sub ORDER BY id ASC",
            (user_id, persona, limit * 2),  # limit is in turns, *2 for messages
        ).fetchall()
        if not expand_tools:
            return [
                {
                    "id": r["id"],
                    "role": r["role"],
                    "content": r["content"],
                    "created_at": r["created_at"],
                }
                for r in rows
            ]
        expanded: list[dict[str, Any]] = []
        for row in rows:
            trace = _parse_tool_trace(row["tool_trace_json"])
            if row["role"] != "assistant" or not trace:
                expanded.append({"role": row["role"], "content": row["content"]})
                continue
            calls: list[dict[str, Any]] = []
            results: list[dict[str, Any]] = []
            for index, item in enumerate(trace):
                call_id = str(item.get("id") or f"call_{row['id']}_{index}")
                calls.append({
                    "id": call_id,
                    "type": "function",
                    "function": {
                        "name": item.get("name") or "",
                        "arguments": item.get("arguments") or "{}",
                    },
                })
                results.append({
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": str(item.get("result") or ""),
                })
            expanded.append({"role": "assistant", "content": "", "tool_calls": calls})
            expanded.extend(results)
            expanded.append({"role": "assistant", "content": row["content"]})
        return expanded''',
)

edit(
    "history.py",
    "class HistoryStore:",
    '''def _parse_tool_trace(raw: str | None) -> list[dict[str, Any]]:
    """Decode a stored tool trace, tolerating legacy or corrupted values."""
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    return data if isinstance(data, list) else []


class HistoryStore:''',
)

# ── ai/base.py ───────────────────────────────────────────────────────────────
edit(
    "ai/base.py",
    "    #: True when this backend can run a tool-use loop with skills.\n    supports_tools: bool = False",
    '''    #: True when this backend can run a tool-use loop with skills.
    supports_tools: bool = False

    #: Tool calls executed during the most recent send()/send_streaming().
    #: The app persists this so history can replay real tool usage.
    last_tool_trace: list[dict[str, Any]] = []''',
)

# ── ai/openai_compat.py ──────────────────────────────────────────────────────
edit(
    "ai/openai_compat.py",
    '''        all_messages = [{"role": "system", "content": system_prompt}, *messages]

        if skills and len(skills) > 0:
            return await self._tool_loop(all_messages, skills)''',
    '''        all_messages = [{"role": "system", "content": system_prompt}, *messages]
        self.last_tool_trace = []

        if skills and len(skills) > 0:
            return await self._tool_loop(all_messages, skills)''',
)

edit(
    "ai/openai_compat.py",
    '''        all_messages = [{"role": "system", "content": system_prompt}, *messages]

        if skills and len(skills) > 0:
            return await self._tool_loop(all_messages, skills, on_chunk=on_chunk)''',
    '''        all_messages = [{"role": "system", "content": system_prompt}, *messages]
        self.last_tool_trace = []

        if skills and len(skills) > 0:
            return await self._tool_loop(all_messages, skills, on_chunk=on_chunk)''',
)

edit(
    "ai/openai_compat.py",
    "        convo: list[dict[str, Any]] = list(messages)\n        tools = skills.openai_tools()",
    '''        convo: list[dict[str, Any]] = list(messages)
        tools = skills.openai_tools()
        trace: list[dict[str, Any]] = []
        self.last_tool_trace = trace''',
)

edit(
    "ai/openai_compat.py",
    '''                logger.info("Tool call: %s(%s)", tc.function.name, args)
                result = await skills.call(tc.function.name, args)''',
    '''                logger.info("Tool call: %s(%s)", tc.function.name, args)
                result = await skills.call(tc.function.name, args)
                trace.append({
                    "id": tc.id,
                    "name": tc.function.name,
                    "arguments": tc.function.arguments or "{}",
                    "result": result,
                })''',
)

# ── ai/claude.py ─────────────────────────────────────────────────────────────
edit(
    "ai/claude.py",
    '''        if skills and len(skills) > 0:
            return await self._tool_loop(messages, system_prompt, skills)''',
    '''        self.last_tool_trace = []
        if skills and len(skills) > 0:
            return await self._tool_loop(messages, system_prompt, skills)''',
)

edit(
    "ai/claude.py",
    '''        if skills and len(skills) > 0:
            # Tool-use loop runs all but the final round non-streaming;''',
    '''        self.last_tool_trace = []
        if skills and len(skills) > 0:
            # Tool-use loop runs all but the final round non-streaming;''',
)

edit(
    "ai/claude.py",
    '''        # Local copy — we mutate it across iterations.
        convo: list[dict[str, Any]] = list(messages)
        tools = _tools_with_cache(skills.anthropic_tools())''',
    '''        # Local copy — we mutate it across iterations.  Tool traces replayed
        # from history arrive in OpenAI shape and are converted to blocks.
        convo: list[dict[str, Any]] = _to_anthropic_messages(messages)
        tools = _tools_with_cache(skills.anthropic_tools())
        trace: list[dict[str, Any]] = []
        self.last_tool_trace = trace''',
)

edit(
    "ai/claude.py",
    '''                logger.info("Tool call: %s(%s)", block.name, block.input)
                result = await skills.call(block.name, block.input or {})''',
    '''                logger.info("Tool call: %s(%s)", block.name, block.input)
                result = await skills.call(block.name, block.input or {})
                trace.append({
                    "id": block.id,
                    "name": block.name,
                    "arguments": json.dumps(block.input or {}, ensure_ascii=False),
                    "result": result,
                })''',
)

edit(
    "ai/claude.py",
    "def _extract_text(content_blocks: list[Any]) -> str:",
    '''def _to_anthropic_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert OpenAI-style tool messages into Anthropic block format.

    History rows with a tool trace expand into ``assistant(tool_calls)``
    plus ``tool`` messages.  Anthropic expects ``assistant`` content blocks
    with ``tool_use`` and a ``user`` message carrying ``tool_result``
    blocks, so such messages are converted here; everything else passes
    through unchanged.
    """
    out: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []

    def flush() -> None:
        if pending:
            out.append({"role": "user", "content": list(pending)})
            pending.clear()

    for message in messages:
        role = message.get("role")
        if role == "assistant" and message.get("tool_calls"):
            flush()
            blocks: list[dict[str, Any]] = []
            if message.get("content"):
                blocks.append({"type": "text", "text": message["content"]})
            for call in message["tool_calls"]:
                function = call.get("function") or {}
                try:
                    args = json.loads(function.get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                blocks.append({
                    "type": "tool_use",
                    "id": call.get("id") or "",
                    "name": function.get("name") or "",
                    "input": args,
                })
            out.append({"role": "assistant", "content": blocks})
        elif role == "tool":
            pending.append({
                "type": "tool_result",
                "tool_use_id": message.get("tool_call_id") or "",
                "content": message.get("content") or "",
            })
        else:
            flush()
            out.append({"role": role, "content": message.get("content") or ""})
    flush()
    return out


def _extract_text(content_blocks: list[Any]) -> str:''',
)

# ── ai/router.py ─────────────────────────────────────────────────────────────
edit(
    "ai/router.py",
    '''        messages = [*history, {"role": "user", "content": user_text}]
        backend = self.get_backend()
        return await backend.send(messages, system_prompt, skills=skills)''',
    '''        messages = [*history, {"role": "user", "content": user_text}]
        backend = self.get_backend()
        self.last_tool_trace = []
        result = await backend.send(messages, system_prompt, skills=skills)
        self.last_tool_trace = list(getattr(backend, "last_tool_trace", []) or [])
        return result''',
)

edit(
    "ai/router.py",
    '''        messages = [*history, {"role": "user", "content": user_text}]
        backend = self.get_backend()
        return await backend.send_streaming(
            messages, system_prompt, on_chunk, skills=skills,
        )''',
    '''        messages = [*history, {"role": "user", "content": user_text}]
        backend = self.get_backend()
        self.last_tool_trace = []
        result = await backend.send_streaming(
            messages, system_prompt, on_chunk, skills=skills,
        )
        self.last_tool_trace = list(getattr(backend, "last_tool_trace", []) or [])
        return result''',
)

# ── app.py ───────────────────────────────────────────────────────────────────
edit(
    "app.py",
    '''                history = self._history_store.get_recent_messages(
                    uid, persona_name, limit=self._config.ai.max_history,
                )''',
    '''                history = self._history_store.get_recent_messages(
                    uid, persona_name, limit=self._config.ai.max_history,
                    expand_tools=True,
                )''',
)

edit(
    "app.py",
    '''            assistant_msg_id = self._history_store.add_message(
                uid, persona_name, "assistant", response,
                backend=self._ai_router.active_backend_name,
            )''',
    '''            assistant_msg_id = self._history_store.add_message(
                uid, persona_name, "assistant", response,
                backend=self._ai_router.active_backend_name,
                tool_trace=getattr(self._ai_router, "last_tool_trace", None) or None,
            )''',
)

# ── memory.py ────────────────────────────────────────────────────────────────
edit(
    "memory.py",
    '''        recent = self._history.get_recent_messages(
            user_id, persona.name, limit=self._config.recent_window,
        )''',
    '''        recent = self._history.get_recent_messages(
            user_id, persona.name, limit=self._config.recent_window,
            expand_tools=True,
        )''',
)

# ── web/routes/messages.py ───────────────────────────────────────────────────
edit(
    "web/routes/messages.py",
    '''            history = hs.get_recent_messages(user_id, persona_name, limit=20)
            # Remove created_at — AI backends expect only role+content
            # Also remove the last user message (send() will add it itself)
            ai_history = [{"role": m["role"], "content": m["content"]} for m in history]''',
    '''            history = hs.get_recent_messages(
                user_id, persona_name, limit=20, expand_tools=True,
            )
            # Keep protocol fields only: the UI's id/created_at are not
            # message content, but tool_calls/tool_call_id must survive.
            ai_history = [
                {k: m[k] for k in ("role", "content", "tool_calls", "tool_call_id") if k in m}
                for m in history
            ]''',
)

edit(
    "web/routes/messages.py",
    '    assistant_msg_id = hs.add_message(user_id, persona_name, "assistant", reply)',
    '''    assistant_msg_id = hs.add_message(
        user_id, persona_name, "assistant", reply,
        tool_trace=getattr(octo._ai_router, "last_tool_trace", None) or None,
    )''',
)

# ── web/routes/api_v1.py ────────────────────────────────────────────────────
edit(
    "web/routes/api_v1.py",
    '''    history = hs.get_recent_messages(user_id, persona, limit=20)
    ai_history = [{"role": m["role"], "content": m["content"]} for m in history]''',
    '''    history = hs.get_recent_messages(user_id, persona, limit=20, expand_tools=True)
    ai_history = [
        {k: m[k] for k in ("role", "content", "tool_calls", "tool_call_id") if k in m}
        for m in history
    ]''',
)

edit(
    "web/routes/api_v1.py",
    '    assistant_msg_id = hs.add_message(user_id, persona, "assistant", reply)',
    '''    assistant_msg_id = hs.add_message(
        user_id, persona, "assistant", reply,
        tool_trace=getattr(octo._ai_router, "last_tool_trace", None) or None,
    )''',
)


def ensure_import(source: str, module: str = "json") -> str:
    if f"\nimport {module}\n" in source or source.startswith(f"import {module}\n"):
        return source
    anchor = "from __future__ import annotations\n"
    if anchor in source:
        return source.replace(anchor, anchor + f"import {module}\n", 1)
    return source


def main() -> int:
    apply = "--apply" in sys.argv

    # 1. Проверка: каждая замена должна встречаться ровно один раз.
    problems = 0
    sources: dict[str, str] = {}
    for rel, old, new in EDITS:
        path = ROOT / rel
        source = sources.get(rel) or path.read_text(encoding="utf-8")
        count = source.count(old)
        if count != 1:
            print(f"[PROBLEM] {rel}: фрагмент встречается {count} раз(а)")
            problems += 1
            continue
        sources[rel] = source.replace(old, new, 1)

    if problems:
        print(f"\nнайдено проблем: {problems} — ничего не записано")
        return 1

    for rel in sources:
        sources[rel] = ensure_import(sources[rel])

    if not apply:
        print("проверка прошла: все замены уникальны (запустите с --apply)")
        for rel, source in sources.items():
            path = ROOT / rel
            before = path.read_text(encoding="utf-8").count("\n")
            after = source.count("\n")
            print(f"  {rel:<28} {before:>5} -> {after:>5} строк")
        return 0

    for rel, source in sources.items():
        path = ROOT / rel
        backup = path.with_suffix(path.suffix + ".bak")
        if not backup.exists():
            shutil.copy2(path, backup)
        path.write_text(source, encoding="utf-8")
        print(f"[ok] записан {rel}")

    print("\nпатч применён. Бэкапы: *.py.bak рядом с файлами")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
