"""Reaction-time benchmark: run harmless tasks with one or more models, print a table.

    python bench.py                                  # default tasks, Haiku + Sonnet
    python bench.py --models claude-haiku-5-5 --tasks notepad
"""
from __future__ import annotations

import argparse
import sys
import time

from opendive import winapi

winapi.set_dpi_awareness()

TASKS = {
    "notepad": "Not Defteri'ni aç, yeni bir sekme aç (mevcut sekmelere dokunma) ve 'OpenDive hız testi {n}' yaz. "
               "Kaydetme.",
    "calc": "Hesap Makinesi'ni aç ve 125 × 8 işlemini hesapla. Sonucu özetinde söyle.",
}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", default=["claude-haiku-5-5", "claude-sonnet-5-5"])
    ap.add_argument("--tasks", nargs="+", default=list(TASKS), choices=list(TASKS))
    args = ap.parse_args()

    from statistics import mean

    from opendive.agent import Agent
    from opendive.config import load_settings

    rows = []
    n = 0
    for model in args.models:
        for task_key in args.tasks:
            n += 1
            settings = load_settings()
            settings.model = model
            settings.max_steps = 12
            agent = Agent(settings, confirm=lambda d, r: False)
            result = agent.run(TASKS[task_key].format(n=n))
            t = result.timings
            rows.append((model, task_key, result.success, len(t), result.seconds,
                         mean(x.observe_ms for x in t) if t else 0, mean(x.ttft_ms for x in t) if t else 0,
                         mean(x.llm_ms for x in t) if t else 0, mean(x.act_ms for x in t) if t else 0,
                         result.summary))
            time.sleep(1.0)

    print("\nmodel               görev    ok   tur  toplam   ekran   ilk-token  model   eylem")
    for m, k, ok, turns, secs, o, ttft, llm, act, _ in rows:
        print(f"{m:19} {k:8} {'✓' if ok else '✗':3} {turns:4} {secs:6.1f}s {o:6.0f}ms {ttft:8.0f}ms "
              f"{llm:6.0f}ms {act:6.0f}ms")
    print()
    for m, k, ok, *_, summary in rows:
        print(f"- {m} / {k}: {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
