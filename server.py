"""MCP-сервер AppLauncher для OpenOcto.

Транспорт: stdio (OpenOcto сам запускает процесс и общается JSON-RPC
по stdin/stdout). Логи идут ТОЛЬКО в stderr — stdout принадлежит протоколу.

Запуск вручную (для отладки):
    C:\\Users\\user\\openocto\\.venv\\Scripts\\python.exe server.py
Процесс молча ждёт JSON-RPC на stdin — это нормальное поведение, а не зависание.

Добавить новый инструмент: написать функцию с аннотациями и декоратором
@mcp.tool(...) — схема аргументов построится сама из подсказок типов.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

# Пакет mcp устанавливается в venv OpenOcto; при запуске системным Python
# подскажем, что делать.
try:
    from mcp.server import MCPServer
except ImportError:  # pragma: no cover - защита от запуска не тем интерпретатором
    sys.stderr.write(
        "Не найден пакет mcp. Запускайте сервер интерпретатором из venv OpenOcto:\n"
        "  C:\\Users\\user\\openocto\\.venv\\Scripts\\python.exe server.py\n"
    )
    raise

import launcher

# ── Логирование ──────────────────────────────────────────────────────────────

LOG_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "mcp_app_launcher"
LOG_FILE = LOG_DIR / "launcher.log"


def _configure_logging() -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(LOG_FILE, encoding="utf-8"))
    except OSError:
        pass  # без файла лога работаем, это не критично

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )


# ── Сервер ───────────────────────────────────────────────────────────────────

mcp = MCPServer(
    name="AppLauncher",
    version="1.0.0",
    description="Управление приложениями Windows: запуск, поиск, ссылки, папки.",
)


@mcp.tool(
    description=(
        "Запустить приложение на компьютере пользователя. "
        "Принимает название на русском или английском («калькулятор», «блокнот», "
        "«хром», «телеграм», «ворд»), имя exe («calc.exe», «notepad») "
        "или полный путь к программе. Работает для любых установленных программ, "
        "включая те, которых нет в списке ярлыков. Возвращает результат запуска."
    )
)
def open_application(app: str) -> str:
    """Запускает приложение по названию, имени exe или полному пути."""
    return launcher.open_app(app)


@mcp.tool(
    description=(
        "Показать список приложений, которые можно запустить. "
        "Используйте, если не знаете точное название. "
        "Необязательный filter сужает список по подстроке."
    )
)
def list_applications(filter: str = "") -> str:  # noqa: A002 - имя для LLM
    """Возвращает список известных приложений, при желании — по фильтру."""
    return launcher.list_apps(filter)


@mcp.tool(description="Открыть ссылку в браузере по умолчанию. Только http и https.")
def open_url(url: str) -> str:
    """Открывает URL в браузере пользователя."""
    return launcher.open_url(url)


@mcp.tool(
    description=(
        "Открыть папку в Проводнике. Без аргумента открывает домашнюю папку "
        "пользователя. Принимает полный путь, например C:\\Users\\user\\Downloads."
    )
)
def open_folder(path: str = "") -> str:
    """Открывает указанную папку (или домашнюю) в Проводнике."""
    return launcher.open_folder(path)


def _force_line_buffering() -> None:
    """stdout — канал протокола: ответ должен уходить сразу, без буфера.

    Когда OpenOcto запускает сервер, stdout — это пайп, а не консоль, поэтому
    Python по умолчанию копит вывод блоками. Без строчной буферизации клиент
    может не дождаться ответа и упасть по таймауту.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(line_buffering=True, encoding="utf-8")  # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            pass


def main() -> None:
    _force_line_buffering()
    _configure_logging()
    logging.getLogger("applauncher").info(
        "AppLauncher starting, python=%s, tools=open_application, "
        "list_applications, open_url, open_folder",
        sys.version.split()[0],
    )
    # transport="stdio" блокирует процесс, читая stdin. Никаких print() ниже!
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
