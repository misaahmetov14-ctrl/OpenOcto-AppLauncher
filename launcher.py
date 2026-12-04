"""Резолвер и запускатор приложений для MCP-сервера AppLauncher (v2).

Что нового по сравнению с v1:
  * индекс собирается из Get-StartApps — это все приложения меню «Пуск»,
    включая UWP из Microsoft Store (46 штук на этой машине), а не только
    ярлыки .lnk в папках;
  * на рабочем столе учитываются не только ярлыки, но и .exe;
  * поиск понимает русские названия для английских ярлыков: «дота» → Dota 2,
    «скайрим» → Skyrim, «вартандер» → War Thunder (транслитерация);
  * запуск UWP идёт через shell:AppsFolder, обычных программ — прямым
    вызовом, ярлыков — os.startfile. Никакого shell=True и cmd /c.

Принципы безопасности не изменились: без оболочки, без аргументов из запроса,
скрипты .bat/.cmd/.ps1 запрещены по умолчанию.
"""

from __future__ import annotations

import difflib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("applauncher")

# ── Настройки ────────────────────────────────────────────────────────────────

EXECUTABLE_SUFFIXES = {".exe", ".lnk", ".url"}
SCRIPT_SUFFIXES = {".bat", ".cmd", ".ps1", ".vbs"}
ALLOW_SCRIPTS = False

INDEX_TTL = 300.0          # кэш индекса приложений, секунды
START_APPS_TTL = 24 * 3600  # кэш Get-StartApps, сутки
LIST_LIMIT = 400

CACHE_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "mcp_app_launcher"
START_APPS_CACHE = CACHE_DIR / "start_apps.json"

URL_PREFIXES = ("http://", "https://")
SAFE_URI_PREFIXES = ("ms-settings:", "ms-windows-store:", "shell:")

# Частые русские/английские обращения. Значение — что искать.
APP_ALIASES: dict[str, str] = {
    "калькулятор": "calc",
    "calculator": "calc",
    "блокнот": "notepad",
    "notepad": "notepad",
    "паинт": "mspaint",
    "пэйнт": "mspaint",
    "paint": "mspaint",
    "проводник": "explorer",
    "explorer": "explorer",
    "командная строка": "cmd",
    "cmd": "cmd",
    "терминал": "wt",
    "terminal": "wt",
    "powershell": "powershell",
    "пауэршелл": "powershell",
    "диспетчер задач": "taskmgr",
    "task manager": "taskmgr",
    "taskmgr": "taskmgr",
    "параметры": "ms-settings:",
    "настройки": "ms-settings:",
    "settings": "ms-settings:",
    "панель управления": "control",
    "control": "control",
    "ножницы": "snippingtool",
    "snippingtool": "snippingtool",
    "хром": "chrome",
    "chrome": "chrome",
    "браузер": "chrome",
    "browser": "chrome",
    "edge": "msedge",
    "эдж": "msedge",
    "firefox": "firefox",
    "фаерфокс": "firefox",
    "опера": "opera",
    "яндекс браузер": "browser",
    "word": "WINWORD.EXE",
    "ворд": "WINWORD.EXE",
    "excel": "EXCEL.EXE",
    "эксель": "EXCEL.EXE",
    "powerpoint": "POWERPNT.EXE",
    "поверпоинт": "POWERPNT.EXE",
    "outlook": "OUTLOOK.EXE",
    "аутлук": "OUTLOOK.EXE",
    "vscode": "code",
    "vs code": "code",
    "код": "code",
    "visual studio code": "code",
    "pycharm": "pycharm64",
    "telegram": "telegram",
    "телеграм": "telegram",
    "телеграмм": "telegram",
    "discord": "discord",
    "дискорд": "discord",
    "whatsapp": "whatsapp",
    "spotify": "spotify",
    "спотифай": "spotify",
    "steam": "steam",
    "стим": "steam",
    "obs": "obs studio",
    "обс": "obs studio",
    "vlc": "vlc",
    "twitch": "twitch",
    "твич": "twitch",
    "roblox": "roblox",
    "роблокс": "roblox",
    "доту": "dota 2",
    "дота": "dota 2",
    "доту 2": "dota 2",
    "dota": "dota 2",
    "скайрим": "skyrim special edition",
    "скайрим 5": "skyrim special edition",
    "вартандер": "war thunder",
    "террария": "terraria",
    "террарию": "terraria",
    "майнкрафт": "minecraft",
    "roblox studio": "roblox studio",
}

_START_MENU_ROOTS = (
    Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
    Path(os.environ.get("ProgramData", "")) / "Microsoft/Windows/Start Menu/Programs",
)

_DESKTOP_ROOTS = (
    Path(os.environ.get("USERPROFILE", "")) / "Desktop",
    Path(os.environ.get("PUBLIC", "")) / "Desktop",
)

# Русская транслитерация: чтобы «дота» находила «Dota 2».
_TRANSLIT_MAP = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "c", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "",
    "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


# ── Модели ───────────────────────────────────────────────────────────────────


@dataclass
class Entry:
    """Одно запускаемое приложение."""

    name: str      # как показывать пользователю
    key: str       # нормализованное имя для поиска
    kind: str      # exe | lnk | url | uwp | uri
    target: str    # путь, AppID или URI
    source: str = ""


@dataclass
class Resolution:
    ok: bool
    entry: Entry | None = None
    message: str = ""
    candidates: list[str] = field(default_factory=list)


# ── Нормализация и поиск ─────────────────────────────────────────────────────


def _norm(text: str) -> str:
    return re.sub(r"[\s_\-\.\,\!\?\+\'\"\(\)\:\;]+", "", text.strip().lower())


def _translit(text: str) -> str:
    out = []
    for char in text.lower():
        out.append(_TRANSLIT_MAP.get(char, char))
    return re.sub(r"[^a-z0-9]+", "", "".join(out))


def _variants(text: str) -> set[str]:
    """Все формы имени, по которым имеет смысл сравнивать."""
    base = _norm(text)
    forms = {base, _translit(text)}
    # Латиница, записанная кириллицей на слух («стим» → steam), ловится
    # нечётким сравнением; здесь только прямые формы и их транслит.
    return {form for form in forms if form}


def _score(query_forms: set[str], entry: Entry) -> float:
    """Насколько запрос похож на приложение. 0 — не подходит."""
    entry_forms = {entry.key, _translit(entry.name)}
    best = 0.0
    for query in query_forms:
        for form in entry_forms:
            if not form:
                continue
            if query == form:
                best = max(best, 100.0)
            elif form.startswith(query):
                # Запрос — начало имени приложения: «дота» → «dota 2».
                best = max(best, 80.0)
            elif query in form:
                best = max(best, 65.0)
            elif len(query) >= 3:
                ratio = difflib.SequenceMatcher(None, query, form).ratio()
                if ratio >= 0.72:
                    best = max(best, ratio * 60.0)
    return best


# ── Источники индекса ────────────────────────────────────────────────────────


def _iter_files(roots: tuple[Path, ...], suffixes: set[str]):
    for root in roots:
        if not root or not root.is_dir():
            continue
        try:
            for path in root.rglob("*"):
                if path.suffix.lower() in suffixes and path.is_file():
                    yield path
        except (PermissionError, OSError) as exc:
            log.debug("skip %s: %s", root, exc)


def _app_paths_registry() -> dict[str, Path]:
    result: dict[str, Path] = {}
    try:
        import winreg
    except ImportError:
        return result
    keys = (
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\App Paths"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\App Paths"),
        (
            winreg.HKEY_LOCAL_MACHINE,
            r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths",
        ),
    )
    for hive, subkey in keys:
        try:
            with winreg.OpenKey(hive, subkey) as root:
                for index in range(winreg.QueryInfoKey(root)[0]):
                    try:
                        name = winreg.EnumKey(root, index)
                        with winreg.OpenKey(root, name) as app_key:
                            value, _ = winreg.QueryValueEx(app_key, "")
                            if value:
                                path = Path(str(value).strip('"'))
                                if path.is_file():
                                    result.setdefault(name.lower(), path)
                    except OSError:
                        continue
        except OSError:
            continue
    return result


def _start_apps() -> list[dict[str, str]]:
    """Список приложений меню «Пуск» через Get-StartApps, с кэшем на сутки.

    Возвращает записи вида {"name": ..., "appid": ...} — сюда попадают и
    UWP-приложения из Store, у которых нет ярлыка .lnk.
    """
    now = time.time()
    if START_APPS_CACHE.is_file():
        try:
            cached = json.loads(START_APPS_CACHE.read_text(encoding="utf-8"))
            if now - float(cached.get("built_at", 0)) < START_APPS_TTL:
                return cached.get("apps", [])
        except (json.JSONDecodeError, OSError, TypeError, ValueError):
            pass

    command = (
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
        "$OutputEncoding=[System.Text.Encoding]::UTF8; "
        "$ProgressPreference='SilentlyContinue'; "
        "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            timeout=60,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            raise RuntimeError(proc.stderr.strip()[:200] or "empty output")
        data = json.loads(proc.stdout)
        if isinstance(data, dict):
            data = [data]
        apps = [
            {"name": str(item.get("Name", "")), "appid": str(item.get("AppID", ""))}
            for item in data
            if item.get("Name") and item.get("AppID")
        ]
    except Exception as exc:  # noqa: BLE001 - источник необязательный
        log.warning("Get-StartApps недоступен: %s", exc)
        if START_APPS_CACHE.is_file():
            try:
                return json.loads(START_APPS_CACHE.read_text(encoding="utf-8")).get("apps", [])
            except (json.JSONDecodeError, OSError):
                return []
        return []

    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        START_APPS_CACHE.write_text(
            json.dumps({"built_at": now, "apps": apps}, ensure_ascii=False),
            encoding="utf-8",
        )
    except OSError:
        pass
    return apps


def _appid_kind(appid: str) -> tuple[str, str]:
    """Как запускать приложение из Get-StartApps."""
    if "!" in appid:  # UWP: Microsoft.WindowsCalculator_8wekyb3d8bbwe!App
        return "uwp", appid
    if ":" in appid and "\\" in appid:  # полный путь к exe
        return "exe", appid
    # `{GUID}\путь\app.exe` или обычный AppID — запускает оболочка
    return "uwp", appid


def build_index(force: bool = False) -> list[Entry]:
    global _index_cache, _index_built_at
    now = time.time()
    if not force and _index_cache is not None and now - _index_built_at < INDEX_TTL:
        return _index_cache

    entries: list[Entry] = []
    seen: set[str] = set()

    def add(name: str, kind: str, target: str, source: str) -> None:
        key = _norm(name)
        if not key or key in seen:
            return
        seen.add(key)
        entries.append(Entry(name=name, key=key, kind=kind, target=target, source=source))

    # 1. Меню «Пуск» и рабочий стол: ярлыки, ссылки, exe.
    desktop_suffixes = EXECUTABLE_SUFFIXES | ({".bat", ".cmd"} if ALLOW_SCRIPTS else set())
    for link in _iter_files(_START_MENU_ROOTS, {".lnk", ".url"}):
        add(link.stem, link.suffix.lower().lstrip("."), str(link), "start menu")
    for item in _iter_files(_DESKTOP_ROOTS, desktop_suffixes):
        add(item.stem, item.suffix.lower().lstrip("."), str(item), "desktop")

    # 2. App Paths — сюда пишут почти все установщики.
    for name, path in _app_paths_registry().items():
        add(Path(name).stem, "exe", str(path), "app paths")

    # 3. PATH — консольные утилиты.
    for exe in ("notepad", "calc", "mspaint", "cmd", "powershell", "explorer"):
        found = shutil.which(exe)
        if found:
            add(Path(found).stem, "exe", found, "PATH")

    # 4. Get-StartApps — самое широкое покрытие, включая UWP.
    for item in _start_apps():
        kind, target = _appid_kind(item["appid"])
        add(item["name"], kind, target, "start apps")

    _index_cache = entries
    _index_built_at = now
    log.info(
        "индекс: %d приложений (start menu/desktop/app paths/PATH/start apps)",
        len(entries),
    )
    return entries


_index_cache: list[Entry] | None = None
_index_built_at: float = 0.0


# ── Поиск ────────────────────────────────────────────────────────────────────


def resolve(query: str) -> Resolution:
    query = (query or "").strip().strip('"')
    if not query:
        return Resolution(False, message="Пустое имя приложения.")

    lowered = query.lower()

    # 1. URI Windows.
    if any(lowered.startswith(prefix) for prefix in SAFE_URI_PREFIXES):
        return Resolution(True, Entry(query, _norm(query), "uri", query, "uri"), f"URI: {query}")

    # 2. Прямой путь к файлу.
    if "\\" in query or "/" in query or Path(query).suffix.lower() in EXECUTABLE_SUFFIXES:
        path = Path(os.path.expandvars(query)).expanduser()
        if path.is_file():
            if path.suffix.lower() not in (EXECUTABLE_SUFFIXES | (SCRIPT_SUFFIXES if ALLOW_SCRIPTS else set())):
                return Resolution(False, message=f"Файл {path.name}: такой тип запрещён к запуску.")
            entry = Entry(path.stem, _norm(path.stem), path.suffix.lower().lstrip("."), str(path), "path")
            return Resolution(True, entry, f"Путь: {path}")
        if "\\" in query or "/" in query:
            return Resolution(False, message=f"Файл не найден: {path}")
        query = Path(query).stem  # «notepad.exe» → искать по имени

    # 3. Алиасы.
    alias = APP_ALIASES.get(lowered) or APP_ALIASES.get(_norm(lowered))
    if alias:
        if any(alias.startswith(prefix) for prefix in SAFE_URI_PREFIXES):
            return Resolution(True, Entry(alias, _norm(alias), "uri", alias, "alias"), f"URI: {alias}")
        found = shutil.which(alias)
        if found:
            entry = Entry(Path(found).stem, _norm(Path(found).stem), "exe", found, "alias")
            return Resolution(True, entry, f"Алиас «{query}» → {Path(found).stem}")
        query = alias  # ищем алиас в индексе

    # 4. PATH.
    found = shutil.which(query)
    if found:
        entry = Entry(Path(found).stem, _norm(Path(found).stem), "exe", found, "PATH")
        return Resolution(True, entry, f"PATH: {Path(found).stem}")

    # 5. Индекс: точные, префиксные, подстрочные и нечёткие совпадения.
    index = build_index()
    query_forms = _variants(query)
    scored = [(entry, _score(query_forms, entry)) for entry in index]
    scored = [(entry, score) for entry, score in scored if score > 0]
    scored.sort(key=lambda pair: (-pair[1], len(pair[0].key)))

    if not scored:
        # Индекс мог устареть после установки программы — обновим один раз.
        index = build_index(force=True)
        scored = [(entry, _score(query_forms, entry)) for entry in index]
        scored = [(entry, score) for entry, score in scored if score > 0]
        scored.sort(key=lambda pair: (-pair[1], len(pair[0].key)))

    if not scored:
        return Resolution(
            False,
            message=(
                f"Приложение «{query}» не найдено. "
                "Скажите list_applications, чтобы посмотреть список."
            ),
        )

    best_entry, best_score = scored[0]
    if best_score >= 80:
        return Resolution(True, best_entry, f"Найдено: {best_entry.name}")

    # Неуверенное совпадение — показываем варианты, а не угадываем.
    close = [entry.name for entry, score in scored[:10] if score >= 40]
    if len(close) == 1:
        return Resolution(True, best_entry, f"Похоже на: {best_entry.name}")
    return Resolution(
        False,
        message=f"«{query}» — неоднозначно. Уточните, какое именно:",
        candidates=close or [entry.name for entry, _ in scored[:10]],
    )


# ── Запуск ───────────────────────────────────────────────────────────────────


def _launch(entry: Entry) -> None:
    if entry.kind == "uwp":
        # Так же, как это делает меню «Пуск»: оболочка сама находит пакет.
        subprocess.Popen(
            ["explorer.exe", f"shell:AppsFolder\\{entry.target}"],
            close_fds=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return
    if entry.kind == "uri":
        os.startfile(entry.target)  # type: ignore[attr-defined]
        return
    path = Path(entry.target)
    if path.suffix.lower() == ".lnk":
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif path.suffix.lower() == ".url":
        webbrowser.open(_read_url_file(path))
    else:
        subprocess.Popen(
            [str(path)],
            cwd=str(path.parent),
            close_fds=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def _read_url_file(path: Path) -> str:
    try:
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.strip().lower().startswith("url="):
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return path.stem


def open_app(query: str) -> str:
    result = resolve(query)
    if not result.ok or result.entry is None:
        if result.candidates:
            return result.message + " " + ", ".join(result.candidates)
        return result.message
    try:
        _launch(result.entry)
    except OSError as exc:
        log.exception("launch failed: %s", result.entry)
        return f"Не удалось запустить «{result.entry.name}»: {exc}"
    log.info("launch: %s -> %s (%s)", query, result.entry.target, result.entry.kind)
    return f"Запущено: {result.entry.name}"


def open_url(url: str) -> str:
    url = (url or "").strip()
    if not url.lower().startswith(URL_PREFIXES):
        return "Можно открывать только ссылки http:// или https://"
    webbrowser.open(url)
    log.info("launch: url -> %s", url)
    return f"Открыто в браузере: {url}"


def open_folder(path: str = "") -> str:
    raw = (path or "").strip().strip('"')
    target = Path(os.path.expandvars(raw)).expanduser() if raw else Path.home()
    if not target.is_dir():
        return f"Папка не найдена: {target}"
    os.startfile(str(target))  # type: ignore[attr-defined]
    log.info("launch: folder -> %s", target)
    return f"Открыта папка: {target}"


def list_apps(filter_text: str = "", limit: int = LIST_LIMIT) -> str:
    index = build_index()
    names = sorted({entry.name for entry in index})
    aliases = sorted({name for name in APP_ALIASES if not name.isascii()})
    merged = sorted(set(names) | set(aliases))

    needle = (filter_text or "").strip().lower()
    if needle:
        needle_forms = _variants(needle)
        merged = [
            name for name in merged
            if any(form in _norm(name) or form in _translit(name) for form in needle_forms)
        ]

    if not merged:
        return f"Ничего не найдено по фильтру «{filter_text}»."

    shown = merged[: max(1, min(limit, LIST_LIMIT))]
    tail = "" if len(merged) <= len(shown) else f"\n… и ещё {len(merged) - len(shown)}"
    return f"Доступно приложений: {len(merged)}.\n" + ", ".join(shown) + tail
