"""Проверка v2: покрытие и русские названия для английских ярлыков."""

from __future__ import annotations

import subprocess
import sys
import time

import launcher

CASES = [
    ("калькулятор", True),
    ("блокнот", True),
    ("хром", True),
    ("стим", True),
    ("телеграм", True),
    ("твич", True),
    ("дота", True),
    ("скайрим", True),
    ("вартандер", True),
    ("террария", True),
    ("роблокс", True),
    ("candy", True),
    ("obs", True),
    ("яндекс музыка", True),
    ("hollow knight", True),
    ("definitely-not-here", False),
]


def main() -> int:
    started = time.perf_counter()
    index = launcher.build_index(force=True)
    print(f"индекс собран за {time.perf_counter() - started:.2f} c: {len(index)} приложений")
    kinds = {}
    for entry in index:
        kinds[entry.kind] = kinds.get(entry.kind, 0) + 1
    print(f"по типам: {kinds}\n")

    passed = 0
    for query, should_find in CASES:
        result = launcher.resolve(query)
        ok = result.ok == should_find
        passed += ok
        if result.ok and result.entry:
            detail = f"{result.entry.name} [{result.entry.kind}] ← {result.entry.source}"
        elif result.candidates:
            detail = "варианты: " + ", ".join(result.candidates[:4])
        else:
            detail = result.message
        print(f"[{'ok' if ok else 'FAIL'}] {query!r:<22} {detail}")

    print(f"\nнайдено верно: {passed}/{len(CASES)}")

    if "--launch" in sys.argv:
        print("\n=== запуск UWP-калькулятора ===")
        print(launcher.open_app("калькулятор"))
        time.sleep(3)
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-Process CalculatorApp -ErrorAction SilentlyContinue | "
             "Select-Object -First 1 -ExpandProperty ProcessName"],
            capture_output=True, text=True, timeout=30,
        ).stdout.strip()
        print(f"процесс CalculatorApp: {out or 'НЕ НАЙДЕН'}")
        if not out:
            return 1
    return 0 if passed == len(CASES) else 1


if __name__ == "__main__":
    raise SystemExit(main())
