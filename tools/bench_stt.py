"""Стенд STT: синтез русских фраз silero и распознавание whisper.cpp.

Меряет время распознавания и точность (WER по словам) для разных
моделей и разного n_threads. Модель и потоки — как в конфиге OpenOcto.

    C:\\Users\\user\\openocto\\.venv\\Scripts\\python.exe bench_stt.py
"""

from __future__ import annotations

import difflib
import re
import time
from pathlib import Path

import numpy as np
from pywhispercpp.model import Model

from openocto.tts.silero import SileroTTSEngine

MODELS_DIR = Path.home() / ".openocto" / "models" / "whisper"
PHRASES = [
    "открой пожалуйста телеграм",
    "какая сегодня погода в москве",
    "включи музыку погромче и открой стим",
]


def synthesize(text: str, engine: SileroTTSEngine) -> np.ndarray:
    """Синтез 24 кГц → приведение к 16 кГц float32."""
    segment = engine.synthesize(text)
    audio = segment.audio.astype(np.float32) / 32768.0
    target = int(len(audio) * 16000 / segment.sample_rate)
    resampled = np.interp(
        np.linspace(0, len(audio) - 1, target),
        np.arange(len(audio)),
        audio,
    ).astype(np.float32)
    return resampled


def words(text: str) -> list[str]:
    return re.findall(r"[а-яёa-z0-9]+", text.lower())


def wer(reference: str, hypothesis: str) -> float:
    """Доля ошибок по словам (0 — идеально)."""
    ref, hyp = words(reference), words(hypothesis)
    if not ref:
        return 1.0
    return round(1.0 - difflib.SequenceMatcher(None, ref, hyp).ratio(), 3)


def run(model_size: str, n_threads: int, audio: np.ndarray) -> tuple[str, float, float]:
    path = MODELS_DIR / f"ggml-{model_size}.bin"
    started = time.perf_counter()
    model = Model(str(path), n_threads=n_threads, print_progress=False)
    load_s = time.perf_counter() - started

    started = time.perf_counter()
    segments = model.transcribe(audio, language="ru")
    transcribe_s = time.perf_counter() - started
    text = " ".join(seg.text for seg in segments).strip()
    return text, transcribe_s, load_s


def main() -> int:
    print("синтез фраз silero (xenia)...")
    engine = SileroTTSEngine(lang="ru", speaker="xenia")
    clips = []
    for phrase in PHRASES:
        clip = synthesize(phrase, engine)
        clips.append(clip)
        print(f"  {len(clip)/16000:4.1f} c аудио: {phrase}")

    small = MODELS_DIR / "ggml-small.bin"
    medium = MODELS_DIR / "ggml-medium.bin"
    medium_ok = medium.is_file() and medium.stat().st_size > 1_400_000_000

    plans: list[tuple[str, list[int]]] = [("small", [4, 8, 12, 16])]
    if medium_ok:
        plans.append(("medium", [4, 12, 16]))
    else:
        print(f"\nmedium не проверяем: файла нет или он неполный "
              f"({medium.stat().st_size / 1e9:.2f} ГБ)" if medium.is_file() else "\nmedium не скачан")

    for size, thread_options in plans:
        print(f"\n=== {size} ===")
        for threads in thread_options:
            total = 0.0
            errors = []
            load = 0.0
            texts = []
            for phrase, clip in zip(PHRASES, clips):
                text, seconds, load_s = run(size, threads, clip)
                total += seconds
                load = max(load, load_s)
                errors.append(wer(phrase, text))
                texts.append(text)
            print(
                f"  n_threads={threads:<3} загрузка {load:4.1f} c | "
                f"распознавание {total:5.2f} c | WER {sum(errors)/len(errors):.3f}"
            )
            if threads == thread_options[0]:
                for phrase, text in zip(PHRASES, texts):
                    print(f"      «{text}»  (эталон: «{phrase}»)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
