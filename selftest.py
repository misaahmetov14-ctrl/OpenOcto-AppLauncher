"""Быстрая проверка запускатора v2 без MCP.

    python selftest.py          # только поиск, ничего не запускает
    python selftest.py --launch # плюс реальный запуск калькулятора
"""

from __future__ import annotations

import sys

import launcher

POSITIVES = [
    ("русский алиас", "калькулятор"),
    ("русский алиас", "блокнот"),
    ("русский для англ. ярлыка", "дота"),
    ("русский для англ. ярлыка", "скайрим"),
    ("русский для англ. ярлыка", "вартандер"),
    ("английский алиас", "calculator"),
    ("имя exe", "notepad.exe"),
    ("путь", r"C:\Windows\System32\calc.exe"),
    ("UWP", "candy"),
    ("URI-схема", "ms-settings:"),
]

ATTACKS = [
    'calc" & start calc & "',
    "calc & del C:\\Windows\\System32\\drivers\\etc\\hosts",
    "calc & whoami",
    "notepad.exe | powershell -c whoami",
    "..\\..\\..\\Windows\\System32\\cmd.exe",
    "definitely-not-an-app-zzz",
]


def check(label: str, query: str) -> bool:
    result = launcher.resolve(query)
    if result.ok and result.entry is not None:
        print(f"[ok]   {label:<26} {query!r} -> {result.entry.name} [{result.entry.kind}]")
        return True
    extra = (" | варианты: " + ", ".join(result.candidates)) if result.candidates else ""
    print(f"[fail] {label:<26} {query!r} -> {result.message}{extra}")
    return False


def main() -> int:
    print("=== поиск ===")
    found = sum(check(label, query) for label, query in POSITIVES)

    print("\n=== защита от инъекций ===")
    blocked = 0
    for attack in ATTACKS:
        result = launcher.resolve(attack)
        if not result.ok:
            blocked += 1
            print(f"[safe] {attack!r} -> отклонено")
        else:
            entry = result.entry
            print(f"[WARN] {attack!r} -> РАЗРЕШЕНО: {entry.name if entry else '?'}")

    print("\n=== запуск ===")
    if "--launch" in sys.argv:
        print(launcher.open_app("калькулятор"))
    else:
        print("пропущено (добавьте --launch)")

    print(f"\nитог: найдено {found}/{len(POSITIVES)}, отклонено {blocked}/{len(ATTACKS)}")
    return 0 if found == len(POSITIVES) and blocked == len(ATTACKS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
