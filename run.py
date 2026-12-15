"""OpenDive entry point.

    python run.py                      # command box + hotkey (Ctrl+Alt+Space)
    python run.py --task "..."         # run one task, then exit
    python run.py --observe [--delay 3]  # print what the agent "sees" and how long it took
"""
from __future__ import annotations

import argparse
import sys
import threading
import time

from opendive import winapi

winapi.set_dpi_awareness()  # before Tk or UIA touch any coordinates


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="OpenDive: Windows computer-use agent")
    parser.add_argument("--task", help="run a single task and exit")
    parser.add_argument("--observe", action="store_true", help="print the current UIA observation")
    parser.add_argument("--screenshot", action="store_true", help="with --observe: also capture a screenshot")
    parser.add_argument("--delay", type=float, default=0, help="seconds to wait before starting")
    parser.add_argument("--no-overlay", action="store_true", help="no on-screen overlay (console only)")
    parser.add_argument("--model", help="override OPENDIVE_MODEL")
    parser.add_argument("--max-steps", type=int, help="override OPENDIVE_MAX_STEPS")
    args = parser.parse_args()

    from opendive.config import load_settings
    settings = load_settings()
    if args.model:
        settings.model = args.model
    if args.max_steps:
        settings.max_steps = args.max_steps

    try:
        import uiautomation as auto
        settings.log_dir.mkdir(parents=True, exist_ok=True)
        auto.Logger.SetLogFile(str(settings.log_dir / "uiautomation.log"))
    except Exception:
        pass

    if args.delay:
        time.sleep(args.delay)

    if args.observe:
        from opendive import screen, uia
        obs = uia.observe(max_elements=settings.max_elements)
        print(obs.render())
        print(f"\n[{len(obs.elements)} öğe, {obs.elapsed_ms:.0f} ms]")
        if args.screenshot:
            t = time.perf_counter()
            b64, _, scale, size = screen.capture(obs.window.rect if obs.window else None)
            print(f"[screenshot {size[0]}x{size[1]}, {len(b64) // 1024} KB base64, "
                  f"{(time.perf_counter() - t) * 1000:.0f} ms]")
        return 0

    if not settings.api_key:
        print("OPENDIVE_API_KEY ayarlı değil. .env.example dosyasını .env olarak kopyalayıp doldurun.")
        return 2

    from opendive.agent import Agent

    if args.task and args.no_overlay:
        def console_confirm(description: str, reason: str) -> bool:
            print(f"\n⚠ Onay gerekiyor ({reason}):\n{description}")
            return input("Onaylıyor musunuz? [e/H] ").strip().lower() in ("e", "evet", "y", "yes")

        agent = Agent(settings, confirm=console_confirm, on_event=print)
        result = agent.run(args.task)
        print(f"Kayıt: {result.log_file}")
        return 0 if result.success else 1

    import tkinter as tk
    from opendive.overlay import ConfirmDialog, Overlay, UiBridge

    root = tk.Tk()
    root.withdraw()
    bridge = UiBridge(root)
    overlay = Overlay(root, bridge)

    if args.task:
        agent = Agent(settings, overlay=overlay, on_event=print)
        agent.executor.confirm = ConfirmDialog(root, bridge, lambda: agent.guard.stopped)
        outcome: dict = {}

        def worker():
            outcome["result"] = agent.run(args.task)
            bridge.call(root.quit)

        threading.Thread(target=worker, name="opendive-agent", daemon=True).start()
        root.mainloop()
        result = outcome.get("result")
        if result:
            print(f"Kayıt: {result.log_file}")
        return 0 if result and result.success else 1

    from opendive.app import CommandBox
    CommandBox(root, bridge, overlay, settings)
    print(f"OpenDive çalışıyor. Kısayol: {settings.hotkey}. Kapatmak için komut penceresini kapatın.")
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
